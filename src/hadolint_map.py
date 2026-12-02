"""Mapping from CIS Docker Benchmark concepts to Hadolint rules.

Only CIS recommendations that concern Dockerfiles (Section 4, "Container
Images and Build File Configuration") have Hadolint equivalents. Each entry
maps phrases (from the CIS recommendation titles, or typical KDE names for
them) to the Hadolint rule IDs that check the same thing. Matching is
case-insensitive on whole words. CIS 4.4, 4.5, 4.8, 4.10 and 4.12 have no
Hadolint counterpart and are intentionally absent.
"""
import re

KEYWORD_RULES = [
    # CIS 4.1 - Ensure that a user for the container has been created
    (["user for the container", "container user", "non-root user", "user instruction",
      "user directive"], ["DL3002"]),
    # CIS 4.2 - Ensure that containers use only trusted base images
    (["trusted base image", "trusted base images", "base image", "base images",
      "image tag", "latest tag"], ["DL3006", "DL3007", "DL3026"]),
    # CIS 4.3 - Ensure that unnecessary packages are not installed in the container
    (["unnecessary packages", "unnecessary package", "unnecessary software"], ["DL3015"]),
    # CIS 4.6 - Ensure that HEALTHCHECK instructions have been added to container images
    (["healthcheck", "health check", "healthcheck instruction"], ["DL3057"]),
    # CIS 4.7 - Ensure update instructions are not used alone in Dockerfiles
    (["update instructions", "update instruction", "apt-get update", "yum update"],
     ["DL3009", "DL3014"]),
    # CIS 4.9 - Ensure that COPY is used instead of ADD in Dockerfiles
    (["copy is used instead of add", "add instruction", "copy instruction",
      "copy instead of add"], ["DL3020"]),
    # CIS 4.11 - Ensure only verified packages are installed
    (["verified packages", "verified package", "package verification", "package versions",
      "package version"], ["DL3008", "DL3013", "DL3016", "DL3018", "DL3028"]),
    # sudo in images (CIS 7.x/5.x of some benchmark versions)
    (["sudo"], ["DL3004"]),
]

_PATTERNS = [(re.compile(r"\b(?:" + "|".join(re.escape(k) for k in keywords) + r")\b",
                         re.IGNORECASE), rules)
             for keywords, rules in KEYWORD_RULES]


def rules_for_text(text):
    """Return the sorted list of Hadolint rule IDs whose phrases appear in text."""
    rules = set()
    for pattern, rule_ids in _PATTERNS:
        if pattern.search(text):
            rules.update(rule_ids)
    return sorted(rules)
