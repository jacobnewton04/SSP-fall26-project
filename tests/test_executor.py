import json
import subprocess

import pandas as pd
import pytest

from src import comparator, executor


def test_load_text_files(tmp_path):
    p1, p2 = tmp_path / "names.txt", tmp_path / "reqs.txt"
    p1.write_text("Base Image\n")
    p2.write_text("Base Image,4.2 Use trusted base images\n")
    assert executor.load_text_files(str(p1), str(p2)) == (
        "Base Image\n", "Base Image,4.2 Use trusted base images\n")
    with pytest.raises(FileNotFoundError):
        executor.load_text_files(str(p1), str(tmp_path / "missing.txt"))


def test_map_differences_to_rules(tmp_path):
    out = tmp_path / "rules.txt"
    assert executor.map_differences_to_rules(
        comparator.NO_NAME_DIFF, comparator.NO_REQ_DIFF, str(out)) == [executor.NO_DIFFERENCES]
    assert out.read_text().strip() == executor.NO_DIFFERENCES

    assert executor.map_differences_to_rules(
        "Audit Rules", "Audit Rules,1.1.3 Ensure auditing is configured for the Docker daemon",
        str(out)) == [executor.NO_MAPPING]

    rules = executor.map_differences_to_rules(
        "Healthcheck", "Healthcheck,4.6 Ensure that HEALTHCHECK instructions have been added",
        str(out))
    assert rules == ["DL3057"]
    assert out.read_text().splitlines() == ["DL3057"]


def test_run_hadolint(tmp_path, monkeypatch):
    dockerfiles = tmp_path / "dockerfiles"
    dockerfiles.mkdir()
    (dockerfiles / "Dockerfile").write_text("FROM ubuntu\nADD . /app\n")
    rules = tmp_path / "rules.txt"
    rules.write_text("DL3020\n")
    fake_exe = tmp_path / "hadolint"
    fake_exe.write_text("")
    findings = [
        {"file": str(dockerfiles / "Dockerfile"), "line": 1, "code": "DL3006",
         "level": "warning", "message": "Always tag the version of an image explicitly"},
        {"file": str(dockerfiles / "Dockerfile"), "line": 2, "code": "DL3020",
         "level": "error", "message": "Use COPY instead of ADD for files and folders"},
    ]
    calls = []

    def fake_run(cmd, capture_output, text, **kwargs):
        calls.append(cmd)
        return subprocess.CompletedProcess(cmd, 0, stdout=json.dumps(findings), stderr="")

    monkeypatch.setattr(executor.subprocess, "run", fake_run)
    df = executor.run_hadolint(str(rules), str(dockerfiles), hadolint_path=str(fake_exe))
    assert isinstance(df, pd.DataFrame)
    assert list(df["RULEID"]) == ["DL3020"]
    assert "--format" in calls[0] and "json" in calls[0]

    rules.write_text(executor.NO_DIFFERENCES + "\n")
    df_all = executor.run_hadolint(str(rules), str(dockerfiles), hadolint_path=str(fake_exe))
    assert sorted(df_all["RULEID"]) == ["DL3006", "DL3020"]


def test_write_csv(tmp_path):
    df = pd.DataFrame([
        {"FilePath": "a/Dockerfile", "Line": 1, "RULEID": "DL3006", "DefaultSeverity": "warning", "Message": "m"},
        {"FilePath": "a/Dockerfile", "Line": 5, "RULEID": "DL3006", "DefaultSeverity": "warning", "Message": "m"},
        {"FilePath": "b/Dockerfile", "Line": 2, "RULEID": "DL3020", "DefaultSeverity": "error", "Message": "m"},
    ])
    out = tmp_path / "results.csv"
    executor.write_csv(df, str(out))
    result = pd.read_csv(out)
    assert list(result.columns) == ["FilePath", "DefaultSeverity", "RULEID", "COUNT"]
    assert result.to_dict("records") == [
        {"FilePath": "a/Dockerfile", "DefaultSeverity": "warning", "RULEID": "DL3006", "COUNT": 2},
        {"FilePath": "b/Dockerfile", "DefaultSeverity": "error", "RULEID": "DL3020", "COUNT": 1},
    ]
