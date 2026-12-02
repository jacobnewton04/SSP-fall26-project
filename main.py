"""Run the full pipeline: Extractor -> Comparator -> Executor.

Usage:
    python main.py docker-cis-v0.pdf docker-cis-v1.pdf [--dockerfiles DIR_OR_ZIP]
                   [--hadolint PATH] [--output-dir outputs]
"""
import argparse
import os
import sys

from src import comparator, executor, extractor

DEFAULT_DOCKERFILE_LOCATIONS = ("dockerfiles", "dockerfiles.zip", "dokcerfiles.zip")


def _doc_name(path):
    return os.path.splitext(os.path.basename(path))[0]


def run(doc1, doc2, dockerfiles=None, hadolint=None, output_dir="outputs",
        primary_prompt="few-shot", model=None):
    # ---- Task 1: Extractor
    print(f"[Task-1] Loading {doc1} and {doc2}")
    text1, text2 = extractor.load_documents(doc1, doc2)

    name1, name2 = _doc_name(doc1), _doc_name(doc2)
    yaml_name2 = name2 if name2 != name1 else f"{name2}-input2"
    run_dir = os.path.join(output_dir, f"{name1}_vs_{name2}")
    os.makedirs(run_dir, exist_ok=True)
    cache_dir = os.path.join(output_dir, ".llm_cache")
    log_path = os.path.join(run_dir, "llm_outputs.txt")
    if os.path.exists(log_path):
        os.remove(log_path)
    yaml1 = os.path.join(run_dir, f"{name1}-kdes.yaml")
    yaml2 = os.path.join(run_dir, f"{yaml_name2}-kdes.yaml")
    for prompt_type in extractor.PROMPT_TYPES:
        for text, name in ((text1, name1), (text2, yaml_name2)):
            print(f"[Task-1] {prompt_type} KDE extraction for {name}")
            extractor.extract_kdes(text, prompt_type, name, output_dir=run_dir,
                                   model=model, log_path=log_path, cache_dir=cache_dir,
                                   write_yaml=(prompt_type == primary_prompt))
    print(f"[Task-1] Wrote {yaml1}, {yaml2}, {log_path}")

    # ---- Task 2: Comparator
    kdes1, kdes2 = comparator.load_yaml_files(yaml1, yaml2)
    names_txt = os.path.join(run_dir, "element_name_differences.txt")
    reqs_txt = os.path.join(run_dir, "element_requirement_differences.txt")
    comparator.compare_element_names(kdes1, kdes2, names_txt)
    comparator.compare_element_requirements(kdes1, kdes2, reqs_txt)
    print(f"[Task-2] Wrote {names_txt}, {reqs_txt}")

    # ---- Task 3: Executor
    names_text, reqs_text = executor.load_text_files(names_txt, reqs_txt)
    rules_txt = os.path.join(run_dir, "hadolint_rules.txt")
    rules = executor.map_differences_to_rules(names_text, reqs_text, rules_txt)
    print(f"[Task-3] Wrote {rules_txt}: {', '.join(rules)}")

    if dockerfiles is None:
        dockerfiles = next((p for p in DEFAULT_DOCKERFILE_LOCATIONS if os.path.exists(p)), None)
    if dockerfiles is None:
        print("[Task-3] No Dockerfile dataset given (--dockerfiles); skipping Hadolint scan.")
        return run_dir
    df = executor.run_hadolint(rules_txt, dockerfiles, hadolint_path=hadolint,
                               cache_dir=os.path.join(output_dir, ".hadolint_cache"))
    csv_path = os.path.join(run_dir, "hadolint_results.csv")
    executor.write_csv(df, csv_path)
    print(f"[Task-3] Hadolint reported {len(df)} findings; wrote {csv_path}")
    skipped = df.attrs.get("skipped_files", [])
    if skipped:
        skipped_path = os.path.join(run_dir, "hadolint_skipped_files.txt")
        with open(skipped_path, "w", encoding="utf-8") as fh:
            fh.write("\n".join(skipped) + "\n")
        print(f"[Task-3] {len(skipped)} Dockerfile(s) crashed Hadolint and were skipped; see {skipped_path}")
    return run_dir


def main(argv=None):
    parser = argparse.ArgumentParser(description="Detect changes between two security "
                                     "requirements PDFs and run Hadolint accordingly.")
    parser.add_argument("doc1", help="first requirements PDF")
    parser.add_argument("doc2", help="second requirements PDF")
    parser.add_argument("--dockerfiles", help="directory or .zip of Dockerfiles to scan")
    parser.add_argument("--hadolint", help="path to the hadolint executable")
    parser.add_argument("--output-dir", default="outputs", help="where results are written")
    parser.add_argument("--primary-prompt", default="few-shot", choices=extractor.PROMPT_TYPES,
                        help="prompt type whose KDEs are saved to the YAML files")
    args = parser.parse_args(argv)
    try:
        run(args.doc1, args.doc2, args.dockerfiles, args.hadolint, args.output_dir,
            args.primary_prompt)
    except (FileNotFoundError, ValueError, TypeError, RuntimeError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
