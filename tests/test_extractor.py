import pytest
import yaml

from src import extractor

SAMPLE_DOC = """Recommendations
4 Container Images and Build File Configuration
4.1 Ensure that a user for the container has been created
(Manual)
Profile Applicability:
Level 1 - Docker - Linux
Description:
Containers should run as a non-root user.
Rationale:
Running as root is risky.
4.9 Ensure that COPY is used instead of ADD in
Dockerfiles (Manual)
Profile Applicability:
Level 1 - Docker - Linux
Description:
You should use the COPY instruction instead of the ADD instruction.
Rationale:
ADD can fetch remote files.
"""

REQS = "[4.1] Ensure that a user for the container has been created"


class FakeModel:
    name = "fake-gemma"

    def generate(self, prompt):
        return ('```yaml\n- name: Container User\n  requirements:\n    - "4.1"\n'
                '- name: Dockerfile Instructions\n  requirements:\n    - "4.9"\n```')


def test_load_documents_validation(tmp_path):
    with pytest.raises(FileNotFoundError):
        extractor.load_documents(str(tmp_path / "missing.pdf"), str(tmp_path / "missing2.pdf"))
    not_pdf = tmp_path / "doc.txt"
    not_pdf.write_text("hello")
    with pytest.raises(ValueError):
        extractor.load_documents(str(not_pdf), str(not_pdf))
    fake_pdf = tmp_path / "fake.pdf"
    fake_pdf.write_bytes(b"this is not a pdf")
    with pytest.raises(ValueError):
        extractor.load_documents(str(fake_pdf), str(fake_pdf))
    with pytest.raises(TypeError):
        extractor.load_documents(None, 42)


def test_build_zero_shot_prompt():
    prompt = extractor.build_zero_shot_prompt(REQS)
    assert isinstance(prompt, str)
    assert REQS in prompt
    assert "Example" not in prompt


def test_build_few_shot_prompt():
    prompt = extractor.build_few_shot_prompt(REQS)
    assert isinstance(prompt, str)
    assert REQS in prompt
    assert "Example 1" in prompt and "Example 2" in prompt


def test_build_chain_of_thought_prompt():
    prompt = extractor.build_chain_of_thought_prompt(REQS)
    assert isinstance(prompt, str)
    assert REQS in prompt
    assert "step by step" in prompt and "Step 1" in prompt and "Answer:" in prompt


def test_extract_kdes(tmp_path):
    kdes = extractor.extract_kdes(SAMPLE_DOC, "few-shot", "cis-r1", output_dir=str(tmp_path),
                                  model=FakeModel())
    assert kdes == {
        "element1": {"name": "Container User",
                     "requirements": ["4.1 Ensure that a user for the container has been created"]},
        "element2": {"name": "Dockerfile Instructions",
                     "requirements": ["4.9 Ensure that COPY is used instead of ADD in Dockerfiles"]},
    }
    saved = yaml.safe_load((tmp_path / "cis-r1-kdes.yaml").read_text())
    assert saved == kdes


def test_log_llm_output(tmp_path):
    log = tmp_path / "llm_outputs.txt"
    extractor.log_llm_output("google/gemma-3-1b-it", "PROMPT TEXT", "zero-shot", "OUTPUT TEXT", str(log))
    content = log.read_text()
    for header, value in [("*LLM Name*", "google/gemma-3-1b-it"), ("*Prompt Used*", "PROMPT TEXT"),
                          ("*Prompt Type*", "zero-shot"), ("*LLM Output*", "OUTPUT TEXT")]:
        assert f"{header}\n{value}" in content
    assert content.index("*LLM Name*") < content.index("*Prompt Used*") \
        < content.index("*Prompt Type*") < content.index("*LLM Output*")
