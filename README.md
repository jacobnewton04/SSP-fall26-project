# Security Requirements Change Detector

Detects changes between two security requirements documents (CIS Docker
Benchmark PDFs), maps the changes to [Hadolint](https://github.com/hadolint/hadolint)
rules and scans a Dockerfile dataset with them. The original assignment text
is in [PROJECT_DESCRIPTION.md](PROJECT_DESCRIPTION.md).

## Team

| Name | Banner ID | University email |
|------|-----------|------------------|
| Jacob Newton | 904303918 | jan0051@auburn.edu |


## LLM used for Task-1

**Gemma-3-1B** (instruction-tuned): [`google/gemma-3-1b-it`](https://huggingface.co/google/gemma-3-1b-it),
run locally with Hugging Face `transformers`, greedy decoding (`do_sample=False`).

## Layout

| Path | Contents |
|------|----------|
| `src/extractor.py` | Task-1: PDF validation, zero-shot / few-shot / chain-of-thought prompts, KDE extraction, LLM logging |
| `src/comparator.py` | Task-2: YAML loading, element-name and element-requirement differences |
| `src/executor.py`, `src/hadolint_map.py` | Task-3: difference → Hadolint rule mapping, Hadolint execution, CSV report |
| `main.py` | Runs Task-1 → Task-2 → Task-3 for two PDFs |
| `tests/` | One test case per function (13 total) |
| `PROMPT.md` | The prompts used |
| `outputs/<doc1>_vs_<doc2>/` | Generated YAML, TEXT and CSV files per input pair |

## Setup

```bash
python3 -m venv comp5700-venv
source comp5700-venv/bin/activate          # Windows: comp5700-venv\Scripts\activate
pip install -r requirements.txt
hf auth login                              # Gemma is gated: accept its license on Hugging Face first
```

Install Hadolint ([releases](https://github.com/hadolint/hadolint/releases)) and either put it on
`PATH`, set `HADOLINT=<path>`, or pass `--hadolint <path>`. Put the Dockerfile dataset at
`./dockerfiles/` (or `./dockerfiles.zip`), or pass `--dockerfiles <dir-or-zip>`. The dataset is not
part of this repository.

## Running

```bash
python main.py docker-cis-v0.pdf docker-cis-v1.pdf --dockerfiles dockerfiles.zip
```

With the binary (built as described below), inside the activated virtual environment:

```bash
./dist/ssp-project docker-cis-v0.pdf docker-cis-v1.pdf --dockerfiles dockerfiles.zip   # Input-1
./dist/ssp-project docker-cis-v0.pdf docker-cis-v2.pdf --dockerfiles dockerfiles.zip   # Input-2
./dist/ssp-project docker-cis-v1.pdf docker-cis-v2.pdf --dockerfiles dockerfiles.zip   # Input-3
./dist/ssp-project docker-cis-v1.pdf docker-cis-v1.pdf --dockerfiles dockerfiles.zip   # Input-4
./dist/ssp-project docker-cis-v2.pdf docker-cis-v2.pdf --dockerfiles dockerfiles.zip   # Input-5
```

On Windows the binary is `dist\ssp-project.exe` (e.g. `dist\ssp-project.exe docker-cis-v0.pdf docker-cis-v1.pdf`).
Run it from the project folder so it finds the PDFs, `hadolint.exe` and the dataset. The first run
downloads Gemma-3-1B (about 2 GB) and needs the Hugging Face login described above.

Each run writes to `outputs/<doc1>_vs_<doc2>/`:

- `<doc>-kdes.yaml` (one per document; KDEs from the few-shot prompt)
- `llm_outputs.txt` (every LLM call for all three prompt types)
- `element_name_differences.txt`, `element_requirement_differences.txt` (Task-2)
- `hadolint_rules.txt`, `hadolint_results.csv` (Task-3)

LLM responses are cached in `outputs/.llm_cache/`, keyed by prompt, so repeated runs (and
identical sections shared by two documents) return identical results without re-running the model.

## Tests

```bash
pytest -v tests/
```

The GitHub Actions workflow in `.github/workflows/tests.yml` runs the same tests on every push and
pull request. The tests use a fake LLM and a mocked Hadolint, so CI needs neither.

## Building the binary

```bash
pyinstaller ssp-project.spec
```

The prebuilt Windows binary `dist/ssp-project.exe` (~210 MB) is stored with
[Git LFS](https://git-lfs.com/) because it exceeds GitHub's 100 MB file limit. Run `git lfs install`
before cloning (or `git lfs pull` after) to download the real file instead of an LFS pointer.

## Submitted outputs

`outputs/<doc1>_vs_<doc2>/` holds the results for all five TA input pairs, including
`hadolint_results.csv` from scanning the course Dockerfile dataset (the dataset itself is not
committed). Dockerfiles that crash Hadolint itself (e.g. `278746914.Dockerfile`, which triggers
Hadolint's internal "Index too large" error) are skipped and listed in each pair's `hadolint_skipped_files.txt`
file; every other file is scanned. GitHub Actions test logs are under the repository's **Actions** tab and copied to
`github-actions-logs/`.
