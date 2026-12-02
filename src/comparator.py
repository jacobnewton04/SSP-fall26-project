"""Task-2: Comparator.

Compares the two KDE YAML files produced by Task-1 and reports differences in
element names and in element requirements.
"""
import os
import re

import yaml

NO_NAME_DIFF = "NO DIFFERENCES IN REGARDS TO ELEMENT NAMES"
NO_REQ_DIFF = "NO DIFFERENCES IN REGARDS TO ELEMENT REQUIREMENTS"


def _validate_kde_dict(data, path):
    if data is None:
        return {}
    if not isinstance(data, dict):
        raise ValueError(f"{path}: top level must be a mapping of elements")
    for key, element in data.items():
        if not isinstance(element, dict) or "name" not in element:
            raise ValueError(f"{path}: element '{key}' must have a 'name' field")
        reqs = element.get("requirements") or []
        if not isinstance(reqs, list):
            raise ValueError(f"{path}: requirements of '{key}' must be a list")
    return data


def load_yaml_files(path1, path2):
    """Load and validate the two KDE YAML files. Returns (dict1, dict2)."""
    loaded = []
    for path in (path1, path2):
        if not isinstance(path, (str, os.PathLike)):
            raise TypeError("YAML path must be a string or path-like object")
        if not os.path.isfile(path):
            raise FileNotFoundError(f"YAML file not found: {path}")
        if not str(path).lower().endswith((".yaml", ".yml")):
            raise ValueError(f"Not a YAML file: {path}")
        with open(path, "r", encoding="utf-8") as fh:
            try:
                data = yaml.safe_load(fh)
            except yaml.YAMLError as exc:
                raise ValueError(f"Malformed YAML in {path}: {exc}") from exc
        loaded.append(_validate_kde_dict(data, path))
    return loaded[0], loaded[1]


def _normalize(text):
    return " ".join(str(text).split()).strip().lower()


def _normalize_req(text):
    # Ignore the leading section number so a renumbered but otherwise
    # unchanged requirement (e.g. "2.15 X" -> "2.16 X") is not a difference.
    return re.sub(r"^\d+(?:\.\d+)*\s+", "", _normalize(text))


def _name_map(kdes):
    """Map normalized element name -> (display name, set of normalized requirements, original reqs)."""
    result = {}
    for element in kdes.values():
        key = _normalize(element["name"])
        reqs = element.get("requirements") or []
        entry = result.setdefault(key, (str(element["name"]).strip(), {}))
        for req in reqs:
            entry[1].setdefault(_normalize_req(req), str(req).strip())
    return result


def compare_element_names(kdes1, kdes2, output_path):
    """Write element names present in only one of the two files. Returns list of names."""
    names1, names2 = _name_map(kdes1), _name_map(kdes2)
    diff_keys = sorted(set(names1) ^ set(names2))
    diffs = [(names1.get(k) or names2.get(k))[0] for k in diff_keys]
    with open(output_path, "w", encoding="utf-8") as fh:
        fh.write("\n".join(diffs) + "\n" if diffs else NO_NAME_DIFF + "\n")
    return diffs


def compare_element_requirements(kdes1, kdes2, output_path):
    """Write NAME,REQU tuples for requirements that differ between the files.

    Covers both elements that exist in only one file (all of their
    requirements) and shared elements whose requirement sets differ.
    Returns the list of (name, requirement) tuples.
    """
    names1, names2 = _name_map(kdes1), _name_map(kdes2)
    diffs = []
    for key in sorted(set(names1) | set(names2)):
        display = (names1.get(key) or names2.get(key))[0]
        reqs1 = names1.get(key, ("", {}))[1]
        reqs2 = names2.get(key, ("", {}))[1]
        for rkey in sorted(set(reqs1) ^ set(reqs2)):
            diffs.append((display, reqs1.get(rkey) or reqs2.get(rkey)))
    with open(output_path, "w", encoding="utf-8") as fh:
        if diffs:
            fh.write("\n".join(f"{name},{req}" for name, req in diffs) + "\n")
        else:
            fh.write(NO_REQ_DIFF + "\n")
    return diffs
