"""Task-3: Executor.

Maps the differences reported by Task-2 to Hadolint rules, runs Hadolint on a
Dockerfile dataset and summarizes the findings in a CSV file.
"""
import csv
import hashlib
import json
import os
import re
import shutil
import subprocess
import tempfile
import zipfile
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait

import pandas as pd

from src.comparator import NO_NAME_DIFF, NO_REQ_DIFF
from src.hadolint_map import rules_for_text

NO_DIFFERENCES = "NO DIFFERENCES FOUND"
NO_MAPPING = "NO MAPPING FOUND"
CSV_HEADERS = ["FilePath", "DefaultSeverity", "RULEID", "COUNT"]
RULE_ID_RE = re.compile(r"^(DL|SC)\d{4}$")
# Hadolint rules whose default severity is "ignore" (not reported unless enabled).
OFF_BY_DEFAULT = {"DL3057"}
FINDING_COLUMNS = ["FilePath", "Line", "RULEID", "DefaultSeverity", "Message"]


def load_text_files(path1, path2):
    """Load the two Task-2 TEXT files. Returns (text1, text2)."""
    texts = []
    for path in (path1, path2):
        if not isinstance(path, (str, os.PathLike)):
            raise TypeError("TEXT path must be a string or path-like object")
        if not os.path.isfile(path):
            raise FileNotFoundError(f"TEXT file not found: {path}")
        if not str(path).lower().endswith(".txt"):
            raise ValueError(f"Not a TEXT file: {path}")
        with open(path, "r", encoding="utf-8") as fh:
            texts.append(fh.read())
    return texts[0], texts[1]


def map_differences_to_rules(names_text, reqs_text, output_path):
    """Decide whether differences exist and map them to Hadolint rules.

    Writes one of NO DIFFERENCES FOUND, NO MAPPING FOUND, or one rule ID per
    line to output_path, and returns the same content as a list of lines.
    """
    names_text, reqs_text = names_text.strip(), reqs_text.strip()
    no_name_diff = names_text in ("", NO_NAME_DIFF)
    no_req_diff = reqs_text in ("", NO_REQ_DIFF)
    if no_name_diff and no_req_diff:
        result = [NO_DIFFERENCES]
    else:
        diff_text = ""
        if not no_name_diff:
            diff_text += names_text + "\n"
        if not no_req_diff:
            diff_text += reqs_text
        result = rules_for_text(diff_text) or [NO_MAPPING]
    with open(output_path, "w", encoding="utf-8") as fh:
        fh.write("\n".join(result) + "\n")
    return result


def _find_hadolint(hadolint_path=None):
    candidates = [hadolint_path, os.environ.get("HADOLINT"),
                  shutil.which("hadolint"), shutil.which("hadolint.exe"),
                  os.path.abspath("hadolint.exe"), os.path.abspath("hadolint")]
    for cand in candidates:
        if cand and os.path.isfile(cand):
            return cand
    raise FileNotFoundError(
        "Hadolint executable not found. Install it, put it on PATH, "
        "set HADOLINT=<path>, or pass --hadolint <path>.")


def _extract_zip(zip_path):
    """Extract a Dockerfile archive once, next to it, skipping macOS metadata."""
    extract_to = os.path.splitext(zip_path)[0] + "_extracted"
    marker = os.path.join(extract_to, ".complete")
    if not os.path.isfile(marker):
        print(f"[Task-3] Extracting {zip_path} to {extract_to} (first run only)")
        root = os.path.realpath(extract_to)
        with zipfile.ZipFile(zip_path) as zf:
            for member in zf.infolist():
                name = member.filename
                if name.startswith("__MACOSX/") or "/._" in name or member.is_dir():
                    continue
                target = os.path.realpath(os.path.join(extract_to, name))
                if not target.startswith(root + os.sep):
                    continue  # skip entries that would escape the target folder
                zf.extract(member, extract_to)
        with open(marker, "w") as fh:
            fh.write("ok\n")
    return extract_to


def _collect_dockerfiles(dockerfile_dir):
    """Return Dockerfile paths under a directory (or inside a .zip archive)."""
    if os.path.isfile(dockerfile_dir) and dockerfile_dir.lower().endswith(".zip"):
        dockerfile_dir = _extract_zip(dockerfile_dir)
    if not os.path.isdir(dockerfile_dir):
        raise FileNotFoundError(f"Dockerfile directory not found: {dockerfile_dir}")
    found = []
    for root, _dirs, files in os.walk(dockerfile_dir):
        if "__MACOSX" in root:
            continue
        for name in files:
            lower = name.lower()
            if lower.startswith("dockerfile") or lower.endswith(".dockerfile"):
                found.append(os.path.join(root, name))
    return dockerfile_dir, sorted(found)


def _relative(path, root):
    """Show a scanned file's path relative to the dataset folder."""
    if not path:
        return path
    try:
        return os.path.relpath(path, root).replace(os.sep, "/")
    except ValueError:
        return path


def _hadolint_json(cmd):
    # Hadolint writes UTF-8 (messages can quote Dockerfile content); decode it
    # explicitly rather than with the Windows default code page.
    proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    output = (proc.stdout or "").strip()
    if proc.returncode != 0 and not output:
        # With --no-fail Hadolint only exits non-zero without output if it was
        # killed or crashed; that is a failure, not "no findings".
        raise HadolintError(proc.returncode, (proc.stderr or "").strip())
    return output


class HadolintError(RuntimeError):
    """Hadolint exited abnormally. A message on stderr means Hadolint itself
    crashed on its input; no message means the process was killed."""

    def __init__(self, returncode, stderr):
        super().__init__(f"hadolint exited with code {returncode}: {stderr[:200]}")
        self.crashed_on_input = bool(stderr)


def _scan_files_individually(cmd, batch, skipped_log):
    """Scan a failed batch one file at a time, skipping files Hadolint crashes on."""
    results = []
    for path in batch:
        try:
            results.extend(_scan_batch(cmd, [path]))
        except HadolintError as exc:
            if not exc.crashed_on_input:
                raise  # killed, not a bad file: leave the batch for a later retry
            print(f"[Task-3]   skipped {os.path.basename(path)}: Hadolint crashed on it", flush=True)
            with open(skipped_log, "a", encoding="utf-8") as fh:
                fh.write(f"{os.path.basename(path)}\t{' '.join(str(exc).split())}\n")
    return results


def _scan_batch(cmd, batch):
    """Run Hadolint on one batch of files and return its parsed JSON findings.

    Raises if Hadolint did not run to completion, so the caller can retry the
    batch instead of recording it as clean.
    """
    output = _hadolint_json(cmd + batch)
    if not output:
        return []
    try:
        return json.loads(output)
    except json.JSONDecodeError:
        # A single unparsable Dockerfile breaks the batch; retry one by one.
        results = []
        for path in batch:
            try:
                results.extend(json.loads(_hadolint_json(cmd + [path]) or "[]"))
            except json.JSONDecodeError:
                continue
        return results


def _scan_cache_file(cache_dir, cmd, dockerfiles):
    digest = hashlib.sha256()
    digest.update("\0".join(cmd[1:]).encode("utf-8"))   # flags, not the exe location
    for path in dockerfiles:
        digest.update(b"\0" + os.path.basename(path).encode("utf-8"))
    return os.path.join(cache_dir, digest.hexdigest() + ".csv.gz")


def run_hadolint(rules_path, dockerfile_dir, hadolint_path=None, batch_size=150, workers=None,
                 cache_dir=None):
    """Run Hadolint on every Dockerfile according to the rules TEXT file.

    If the file says NO DIFFERENCES FOUND or NO MAPPING FOUND all rules are
    applied; otherwise only the listed rule IDs are reported. Batches of
    files are scanned in parallel. If cache_dir is given, the results of an
    identical scan (same flags and files) are reused instead of rescanning.
    Returns a DataFrame with columns FilePath, Line, RULEID, DefaultSeverity,
    Message.
    """
    with open(rules_path, "r", encoding="utf-8") as fh:
        lines = [ln.strip() for ln in fh if ln.strip()]
    selected = [ln for ln in lines if RULE_ID_RE.match(ln)]
    run_all = not selected or lines[0] in (NO_DIFFERENCES, NO_MAPPING)

    exe = _find_hadolint(hadolint_path)
    root, dockerfiles = _collect_dockerfiles(dockerfile_dir)
    # --no-fail keeps a zero exit code when issues are found. Rules that
    # are off by default (e.g. DL3057) are switched on only when selected.
    cmd = [exe, "--no-fail", "--format", "json"]
    if not run_all:
        for rule in selected:
            if rule in OFF_BY_DEFAULT:
                cmd += ["--warning", rule]
    work_dir = cache_dir or tempfile.mkdtemp(prefix="hadolint_scan_")
    os.makedirs(work_dir, exist_ok=True)
    cache_file = _scan_cache_file(work_dir, cmd, dockerfiles)
    if not os.path.isfile(cache_file):
        _scan_to_disk(cmd, dockerfiles, root, cache_file, batch_size,
                      workers or os.cpu_count() or 4, run_all, selected)
    else:
        print(f"[Task-3] Reusing identical Hadolint scan from {cache_file}")
    df = _read_findings(cache_file)
    skipped_log = cache_file[:-len(".csv.gz")] + ".skipped.txt"
    skipped = []
    if os.path.isfile(skipped_log):
        with open(skipped_log, "r", encoding="utf-8") as fh:
            skipped = sorted({ln.rstrip("\n") for ln in fh if ln.strip()})
    if not cache_dir:
        shutil.rmtree(work_dir, ignore_errors=True)
    if not run_all:
        df = df[df["RULEID"].isin(selected)].reset_index(drop=True)
    df.attrs["skipped_files"] = skipped   # "<file>\t<reason>" for files Hadolint crashed on
    return df


def _scan_to_disk(cmd, dockerfiles, root, cache_file, batch_size, workers, run_all, selected):
    """Scan all batches, streaming findings to disk so the scan can resume.

    Findings are appended to <cache>.partial.csv (tagged with their batch
    number) as each batch finishes, and the batch number is then appended to
    <cache>.done. Memory use therefore stays flat, and if the process is
    stopped, the next run skips completed batches. Rows of a batch that was
    being written when the process stopped are discarded on resume because
    that batch never reached the .done file.
    """
    base = cache_file[:-len(".csv.gz")]
    partial, done_path = base + ".partial.csv", base + ".done"
    skipped_log = base + ".skipped.txt"   # files Hadolint itself crashed on
    done = set()
    if os.path.isfile(done_path):
        with open(done_path, "r", encoding="utf-8") as fh:
            done = {int(ln) for ln in fh if ln.strip().isdigit()}
    batches = [dockerfiles[i:i + batch_size] for i in range(0, len(dockerfiles), batch_size)]
    todo = [i for i in range(len(batches)) if i not in done]
    print(f"[Task-3] Scanning {len(dockerfiles)} Dockerfiles with Hadolint "
          f"({'all rules' if run_all else ', '.join(selected)})"
          + (f"; resuming, {len(done)}/{len(batches)} batches already done" if done else ""),
          flush=True)

    new_file = not os.path.isfile(partial)
    step = max(1, len(batches) // 20)
    with open(partial, "a", encoding="utf-8", newline="") as out, \
            open(done_path, "a", encoding="utf-8") as done_fh, \
            ThreadPoolExecutor(max_workers=workers) as pool:
        writer = csv.writer(out)
        if new_file:
            writer.writerow(["Batch"] + FINDING_COLUMNS)

        def record(index, results):
            for item in results:
                code = item.get("code")
                writer.writerow([index, _relative(item.get("file"), root), item.get("line"), code,
                                 "ignore" if code in OFF_BY_DEFAULT else item.get("level"),
                                 item.get("message")])
            out.flush()
            # Only after its rows are on disk is a batch marked as done.
            done_fh.write(f"{index}\n")
            done_fh.flush()
            done.add(index)
            if len(done) % step == 0 or len(done) == len(batches):
                print(f"[Task-3]   {min(len(done) * batch_size, len(dockerfiles))}/"
                      f"{len(dockerfiles)} files scanned", flush=True)

        # Keep only a few batches in flight and drop each future once its
        # findings are written, so finished results never pile up in memory.
        failed, in_flight, queue = [], {}, iter(todo)
        while True:
            for index in queue:
                in_flight[pool.submit(_scan_batch, cmd, batches[index])] = index
                if len(in_flight) >= workers * 2:
                    break
            if not in_flight:
                break
            finished, _ = wait(in_flight, return_when=FIRST_COMPLETED)
            for future in finished:
                index = in_flight.pop(future)
                try:
                    record(index, future.result())
                except Exception as exc:
                    print(f"[Task-3]   batch {index} failed ({exc}); will retry", flush=True)
                    failed.append(index)
            del finished
        for index in failed:  # retry failed batches file by file
            try:
                record(index, _scan_files_individually(cmd, batches[index], skipped_log))
            except Exception as exc:
                print(f"[Task-3]   batch {index} failed again ({exc})", flush=True)
    missing = len(batches) - len(done)
    if missing:
        raise RuntimeError(f"Hadolint scan incomplete: {missing} batch(es) failed. "
                           "Run again to resume; only the unfinished batches will be scanned.")

    # Keep only rows from completed batches, then publish the finished scan.
    df = _read_findings(partial, extra=["Batch"])
    df = df[df["Batch"].isin(done)].drop(columns="Batch")
    df.to_csv(cache_file, index=False)
    del df
    os.remove(partial)
    os.remove(done_path)


def _read_findings(path, extra=()):
    # Repeated text columns as categories keep a multi-million-row scan small.
    df = pd.read_csv(path, dtype={"FilePath": "category", "RULEID": "category",
                                  "DefaultSeverity": "category", "Message": "category"},
                     keep_default_na=False)
    return df[list(extra) + FINDING_COLUMNS]


def write_csv(df, output_path):
    """Aggregate scan results into FilePath, DefaultSeverity, RULEID, COUNT."""
    if df.empty:
        summary = pd.DataFrame(columns=CSV_HEADERS)
    else:
        summary = (df.groupby(["FilePath", "DefaultSeverity", "RULEID"], observed=True)
                     .size().reset_index(name="COUNT"))[CSV_HEADERS]
    summary.to_csv(output_path, index=False)
    return summary
