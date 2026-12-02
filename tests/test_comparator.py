import pytest
import yaml

from src import comparator

KDES1 = {
    "element1": {"name": "Container User", "requirements": ["4.1 Create a container user"]},
    "element2": {"name": "Base Image", "requirements": ["4.2 Use trusted base images"]},
}
KDES2 = {
    "element1": {"name": "Container User",
                 "requirements": ["4.1 Create a container user", "5.1 Do not run as root"]},
    "element2": {"name": "Healthcheck", "requirements": ["4.6 Add HEALTHCHECK"]},
}


def test_load_yaml_files(tmp_path):
    p1, p2 = tmp_path / "a-kdes.yaml", tmp_path / "b-kdes.yaml"
    p1.write_text(yaml.safe_dump(KDES1))
    p2.write_text(yaml.safe_dump(KDES2))
    assert comparator.load_yaml_files(str(p1), str(p2)) == (KDES1, KDES2)
    bad = tmp_path / "bad.yaml"
    bad.write_text("element1:\n  requirements: [x]\n")  # missing name
    with pytest.raises(ValueError):
        comparator.load_yaml_files(str(p1), str(bad))
    with pytest.raises(FileNotFoundError):
        comparator.load_yaml_files(str(p1), str(tmp_path / "missing.yaml"))


def test_compare_element_names(tmp_path):
    out = tmp_path / "names.txt"
    assert comparator.compare_element_names(KDES1, KDES2, str(out)) == ["Base Image", "Healthcheck"]
    assert out.read_text().splitlines() == ["Base Image", "Healthcheck"]
    comparator.compare_element_names(KDES1, KDES1, str(out))
    assert out.read_text().strip() == comparator.NO_NAME_DIFF


def test_compare_element_requirements(tmp_path):
    out = tmp_path / "reqs.txt"
    comparator.compare_element_requirements(KDES1, KDES2, str(out))
    assert out.read_text().splitlines() == [
        "Base Image,4.2 Use trusted base images",
        "Container User,5.1 Do not run as root",
        "Healthcheck,4.6 Add HEALTHCHECK",
    ]
    comparator.compare_element_requirements(KDES2, KDES2, str(out))
    assert out.read_text().strip() == comparator.NO_REQ_DIFF
    renumbered = {"element1": {"name": "Container User",
                               "requirements": ["4.2 Create a container user", "5.2 Do not run as root"]},
                  "element2": {"name": "Healthcheck", "requirements": ["4.7 Add HEALTHCHECK"]}}
    comparator.compare_element_requirements(KDES2, renumbered, str(out))
    assert out.read_text().strip() == comparator.NO_REQ_DIFF
