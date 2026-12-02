"""Task-1: Extractor.

Validates two security requirements PDFs, builds zero-shot / few-shot /
chain-of-thought prompts, and uses Gemma-3-1B to identify key data elements
(KDEs) and the requirements that map to them.
"""
import hashlib
import json
import os
import re

import yaml

MODEL_NAME = "google/gemma-3-1b-it"
PROMPT_TYPES = ("zero-shot", "few-shot", "chain-of-thought")
MAX_PDF_BYTES = 50 * 1024 * 1024
CHUNK_SIZE = 12          # recommendations per LLM call
DESC_CHARS = 160         # description characters kept per recommendation

_HEADING_RE = re.compile(r"^(\d+(?:\.\d+)+)\s+(\S.*)$")
_STATUS_RE = re.compile(r"\s*\((?:Automated|Manual)\)\s*", re.IGNORECASE)


# --------------------------------------------------------------------------
# Function 1: input validation / loading
# --------------------------------------------------------------------------
def _validate_pdf(path):
    if not isinstance(path, (str, os.PathLike)):
        raise TypeError("Document path must be a string or path-like object")
    path = os.fspath(path)
    if not path.strip():
        raise ValueError("Document path is empty")
    if not path.lower().endswith(".pdf"):
        raise ValueError(f"Not a PDF file: {path}")
    if not os.path.isfile(path):
        raise FileNotFoundError(f"Document not found: {path}")
    size = os.path.getsize(path)
    if size == 0:
        raise ValueError(f"Document is empty: {path}")
    if size > MAX_PDF_BYTES:
        raise ValueError(f"Document is larger than {MAX_PDF_BYTES} bytes: {path}")
    with open(path, "rb") as fh:
        if fh.read(5) != b"%PDF-":
            raise ValueError(f"File is not a valid PDF (bad header): {path}")
    return path


def _pdf_text(path):
    import logging
    from pypdf import PdfReader
    logging.getLogger("pypdf").setLevel(logging.ERROR)
    try:
        reader = PdfReader(path)
        text = "\n".join(page.extract_text() or "" for page in reader.pages)
    except Exception as exc:
        raise ValueError(f"Could not read PDF {path}: {exc}") from exc
    if not text.strip():
        raise ValueError(f"No extractable text in {path}")
    return text


def load_documents(path1, path2):
    """Validate both PDF inputs and return their extracted text as (text1, text2)."""
    p1, p2 = _validate_pdf(path1), _validate_pdf(path2)
    return _pdf_text(p1), _pdf_text(p2)


def parse_requirements(text):
    """Split CIS benchmark text into recommendations.

    Returns a list of dicts {id, title, description}. A recommendation is a
    numbered heading (possibly wrapped over several lines) that is followed
    by a "Profile Applicability:" line.
    """
    lines = [ln.strip() for ln in text.splitlines()]
    recs, seen = [], set()
    for i, line in enumerate(lines):
        match = _HEADING_RE.match(line)
        if not match or "...." in line:
            continue
        # The heading may wrap; look a few lines ahead for the profile marker.
        for j in range(i + 1, min(i + 6, len(lines))):
            if lines[j].startswith("Profile Applicability"):
                break
            if _HEADING_RE.match(lines[j]):
                j = None
                break
        else:
            j = None
        if j is None:
            continue
        rec_id = match.group(1)
        if rec_id in seen:
            continue
        title = " ".join([match.group(2)] + lines[i + 1:j])
        title = " ".join(_STATUS_RE.sub(" ", title).split())
        description = ""
        for k in range(j, min(j + 40, len(lines))):
            if lines[k].startswith("Description:"):
                body = []
                for m in range(k + 1, min(k + 30, len(lines))):
                    if lines[m].startswith(("Rationale:", "Impact:", "Audit:")):
                        break
                    body.append(lines[m])
                description = " ".join(" ".join(body).split())
                break
        seen.add(rec_id)
        recs.append({"id": rec_id, "title": title, "description": description})
    return recs


def chunk_requirements(recs, size=CHUNK_SIZE):
    """Group recommendations by top-level section, then split into chunks.

    Chunking per section keeps a change in one section from shifting the
    chunk boundaries (and thus the LLM input) of every later section.
    """
    sections = {}
    for rec in recs:
        sections.setdefault(rec["id"].split(".")[0], []).append(rec)
    chunks = []
    for section in sections.values():
        n = -(-len(section) // size)              # number of chunks, rounded up
        step = -(-len(section) // n)              # balanced chunk size
        chunks.extend(section[i:i + step] for i in range(0, len(section), step))
    return chunks


def format_requirements(recs):
    """Render recommendations as the compact text block embedded in prompts."""
    out = []
    for rec in recs:
        desc = rec["description"][:DESC_CHARS].rsplit(" ", 1)[0] if len(rec["description"]) > DESC_CHARS else rec["description"]
        out.append(f"[{rec['id']}] {rec['title']}" + (f" -- {desc}" if desc else ""))
    return "\n".join(out)


# --------------------------------------------------------------------------
# Functions 2-4: prompt construction
# --------------------------------------------------------------------------
_TASK = (
    "You are a security requirements analyst. A key data element (KDE) is the "
    "configuration item, artifact or resource that a security requirement "
    "governs (for example: 'Container User', 'Base Image', 'Audit Rules', "
    "'TLS Certificates'). A KDE name is a short noun phrase, never the "
    "requirement sentence itself. One KDE can map to multiple requirements."
)

_FORMAT = (
    "Output ONLY YAML, as a list where each item has a 'name' (a short KDE "
    "name of 1-4 words) and 'requirements' (a list of the requirement IDs in "
    "square brackets that map to that KDE). Every requirement ID must be used. "
    "Do not add any other text. Use exactly this structure:\n"
    "- name: <KDE name>\n"
    "  requirements:\n"
    "    - \"<requirement ID>\"\n"
    "    - \"<requirement ID>\""
)

_FEW_SHOT_EXAMPLES = """Example 1
Requirements:
[1.1] Ensure a separate partition for containers has been created
[1.5] Ensure auditing is configured for the Docker daemon
[1.6] Ensure auditing is configured for Docker files and directories - /var/lib/docker
Output:
- name: Container Partition
  requirements:
    - "1.1"
- name: Audit Rules
  requirements:
    - "1.5"
    - "1.6"

Example 2
Requirements:
[6.1] Ensure that the TLS CA certificate file ownership is set to root:root
[6.2] Ensure that the TLS CA certificate file permissions are set to 444 or more restrictive
[7.1] Ensure that sudo is not installed in the image
Output:
- name: TLS CA Certificate
  requirements:
    - "6.1"
    - "6.2"
- name: Image Packages
  requirements:
    - "7.1"
"""


def build_zero_shot_prompt(document_text):
    """Zero-shot prompt: task instructions only, no examples."""
    return (f"{_TASK}\n\nIdentify the key data elements in the following "
            f"security requirements.\n{_FORMAT}\n\n"
            f"Requirements:\n{document_text}\n\nOutput:\n")


def build_few_shot_prompt(document_text):
    """Few-shot prompt: task instructions plus worked examples."""
    return (f"{_TASK}\n\nIdentify the key data elements in the security "
            f"requirements, following the examples.\n{_FORMAT}\n\n"
            f"{_FEW_SHOT_EXAMPLES}\nNow do the same.\n"
            f"Requirements:\n{document_text}\n\nOutput:\n")


def build_chain_of_thought_prompt(document_text):
    """Chain-of-thought prompt: asks the model to reason step by step first."""
    return (f"{_TASK}\n\nIdentify the key data elements in the following "
            f"security requirements. Let's think step by step.\n"
            f"Step 1: For each requirement, find the configuration item, file, "
            f"setting or resource it protects, and give it a short KDE name. "
            f"Write one line per requirement in the form:\n"
            f"[<requirement ID>] protects <item> -> KDE: <KDE name>\n"
            f"Step 2: Group requirements that have the same KDE name.\n"
            f"Step 3: Write the line 'Answer:' followed by the grouped result.\n"
            f"The answer must follow this rule: {_FORMAT}\n\n"
            f"Requirements:\n{document_text}\n")


PROMPT_BUILDERS = {
    "zero-shot": build_zero_shot_prompt,
    "few-shot": build_few_shot_prompt,
    "chain-of-thought": build_chain_of_thought_prompt,
}


# --------------------------------------------------------------------------
# Function 5: KDE extraction with Gemma-3-1B
# --------------------------------------------------------------------------
class GemmaModel:
    """Thin wrapper around the Hugging Face pipeline for Gemma-3-1B-it."""

    name = MODEL_NAME

    def __init__(self, max_new_tokens=600):
        import torch
        from transformers import pipeline
        self.max_new_tokens = max_new_tokens
        self.pipe = pipeline("text-generation", model=MODEL_NAME,
                             device="cuda" if torch.cuda.is_available() else "cpu",
                             torch_dtype=torch.bfloat16)

    def generate(self, prompt):
        messages = [{"role": "user", "content": [{"type": "text", "text": prompt}]}]
        out = self.pipe(messages, max_new_tokens=self.max_new_tokens, do_sample=False)
        return out[0]["generated_text"][-1]["content"]


_MODEL = None


def get_model():
    global _MODEL
    if _MODEL is None:
        _MODEL = GemmaModel()
    return _MODEL


def _parse_llm_yaml(output, valid_ids):
    """Extract [(kde name, [requirement ids])] from raw LLM output."""
    text = output
    if "Answer:" in text and "- name" in text.split("Answer:", 1)[1]:
        text = text.split("Answer:", 1)[1]
    text = re.sub(r"```(?:yaml)?", "", text)
    start = text.find("- name")
    if start == -1:
        # Chain-of-thought fallback: use the "[id] ... -> KDE: name" reasoning lines.
        groups = {}
        for rid, item, name in re.findall(
                r"\[?(\d+(?:\.\d+)+)\]?[^\n]*?(?:protects\s+([^\n]*?)\s*)?->\s*KDE:\s*([^\n]+)", output):
            if _is_sentence(name) and item:
                name = item
            name = _clean_name(name)
            if rid in valid_ids and name:
                ids = groups.setdefault(name, [])
                if rid not in ids:
                    ids.append(rid)
        return list(groups.items())
    text = text[start:]
    try:
        # BaseLoader keeps every scalar a string, so an unquoted 3.20 stays "3.20".
        data = yaml.load(text, Loader=yaml.BaseLoader)
    except yaml.YAMLError:
        data = None
    if not isinstance(data, list):
        # Fall back to a line-based parse for slightly malformed YAML.
        data, current = [], None
        for line in text.splitlines():
            m_name = re.match(r"\s*-\s*name:\s*(.+)", line)
            m_req = re.match(r"\s*-\s*\"?\[?([\d.]+)\]?\"?\s*$", line)
            if m_name:
                current = {"name": m_name.group(1).strip().strip("'\""), "requirements": []}
                data.append(current)
            elif m_req and current is not None:
                current["requirements"].append(m_req.group(1))
    result = []
    for item in data:
        if not isinstance(item, dict) or not item.get("name"):
            continue
        reqs = item.get("requirements") or []
        if not isinstance(reqs, list):
            reqs = [reqs]
        ids = []
        for req in reqs:
            rid = str(req).strip().strip("[]\"' ")
            if rid in valid_ids and rid not in ids:
                ids.append(rid)
        name = _clean_name(item["name"])
        if ids and name:
            result.append((name, ids))
    return result


def _is_sentence(name):
    words = name.split()
    return len(words) > 6 or (words and words[0].lower() in ("ensure", "verify", "do", "restrict"))


def _clean_name(name):
    name = re.sub(r"^\s*(?:KDE|name)\s*:\s*", "", str(name), flags=re.IGNORECASE)
    name = " ".join(name.strip().strip("*'\"`").rstrip(".").split())
    return name.title()


def _cache_path(cache_dir, prompt):
    key = hashlib.sha256((MODEL_NAME + "\0" + prompt).encode("utf-8")).hexdigest()
    return os.path.join(cache_dir, key + ".json")


def extract_kdes(document_text, prompt_type, doc_name, output_dir="outputs",
                 model=None, log_path=None, cache_dir=None, write_yaml=True):
    """Identify KDEs in a document with Gemma-3-1B using the given prompt type.

    The document is split into recommendations and sent to the model in
    chunks. Results are merged into {elementN: {name, requirements}} and,
    when write_yaml is set, saved to <output_dir>/<doc_name>-kdes.yaml.
    Every LLM call is logged to log_path (if given). Identical prompts are
    served from cache_dir (if given) so repeated runs are deterministic.
    """
    if prompt_type not in PROMPT_BUILDERS:
        raise ValueError(f"Unknown prompt type '{prompt_type}'. Use one of {PROMPT_TYPES}")
    recs = parse_requirements(document_text)
    if not recs:
        raise ValueError(f"No requirements found in document '{doc_name}'")
    by_id = {rec["id"]: rec for rec in recs}

    merged = {}  # normalized name -> (display name, [requirement texts])
    for chunk in chunk_requirements(recs):
        prompt = PROMPT_BUILDERS[prompt_type](format_requirements(chunk))
        output = None
        cache_file = _cache_path(cache_dir, prompt) if cache_dir else None
        if cache_file and os.path.isfile(cache_file):
            with open(cache_file, "r", encoding="utf-8") as fh:
                output = json.load(fh)["output"]
        if output is None:
            model = model or get_model()
            output = model.generate(prompt)
            if cache_file:
                os.makedirs(cache_dir, exist_ok=True)
                with open(cache_file, "w", encoding="utf-8") as fh:
                    json.dump({"prompt": prompt, "output": output}, fh)
        if log_path:
            log_llm_output(getattr(model, "name", MODEL_NAME), prompt, prompt_type, output, log_path)
        for name, ids in _parse_llm_yaml(output, {r["id"] for r in chunk}):
            entry = merged.setdefault(name.lower(), (name, []))
            for rid in ids:
                req_text = f"{rid} {by_id[rid]['title']}"
                if req_text not in entry[1]:
                    entry[1].append(req_text)

    kdes = {f"element{i}": {"name": name, "requirements": reqs}
            for i, (name, reqs) in enumerate(merged.values(), start=1)}
    if write_yaml:
        os.makedirs(output_dir, exist_ok=True)
        with open(os.path.join(output_dir, f"{doc_name}-kdes.yaml"), "w", encoding="utf-8") as fh:
            yaml.safe_dump(kdes, fh, sort_keys=False, allow_unicode=True, width=1000)
    return kdes


# --------------------------------------------------------------------------
# Function 6: LLM output logging
# --------------------------------------------------------------------------
def log_llm_output(llm_name, prompt, prompt_type, output, log_path):
    """Append one LLM interaction to a TEXT file in the required format."""
    os.makedirs(os.path.dirname(os.path.abspath(log_path)), exist_ok=True)
    with open(log_path, "a", encoding="utf-8") as fh:
        fh.write(f"*LLM Name*\n{llm_name}\n"
                 f"*Prompt Used*\n{prompt}\n"
                 f"*Prompt Type*\n{prompt_type}\n"
                 f"*LLM Output*\n{output}\n\n")
