# Prompts

All prompts are sent to `google/gemma-3-1b-it` (Gemma-3-1B). Each CIS benchmark PDF is split into
its numbered recommendations, grouped by top-level section into chunks of at most 12, and each chunk
is substituted for `{REQUIREMENTS}` as lines of the form `[<id>] <title> -- <short description>`.
The source of truth is `src/extractor.py`.

## zero-shot

```text
You are a security requirements analyst. A key data element (KDE) is the configuration item, artifact or resource that a security requirement governs (for example: 'Container User', 'Base Image', 'Audit Rules', 'TLS Certificates'). A KDE name is a short noun phrase, never the requirement sentence itself. One KDE can map to multiple requirements.

Identify the key data elements in the following security requirements.
Output ONLY YAML, as a list where each item has a 'name' (a short KDE name of 1-4 words) and 'requirements' (a list of the requirement IDs in square brackets that map to that KDE). Every requirement ID must be used. Do not add any other text. Use exactly this structure:
- name: <KDE name>
  requirements:
    - "<requirement ID>"
    - "<requirement ID>"

Requirements:
{REQUIREMENTS}

Output:
```

## few-shot

```text
You are a security requirements analyst. A key data element (KDE) is the configuration item, artifact or resource that a security requirement governs (for example: 'Container User', 'Base Image', 'Audit Rules', 'TLS Certificates'). A KDE name is a short noun phrase, never the requirement sentence itself. One KDE can map to multiple requirements.

Identify the key data elements in the security requirements, following the examples.
Output ONLY YAML, as a list where each item has a 'name' (a short KDE name of 1-4 words) and 'requirements' (a list of the requirement IDs in square brackets that map to that KDE). Every requirement ID must be used. Do not add any other text. Use exactly this structure:
- name: <KDE name>
  requirements:
    - "<requirement ID>"
    - "<requirement ID>"

Example 1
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

Now do the same.
Requirements:
{REQUIREMENTS}

Output:
```

## chain-of-thought

```text
You are a security requirements analyst. A key data element (KDE) is the configuration item, artifact or resource that a security requirement governs (for example: 'Container User', 'Base Image', 'Audit Rules', 'TLS Certificates'). A KDE name is a short noun phrase, never the requirement sentence itself. One KDE can map to multiple requirements.

Identify the key data elements in the following security requirements. Let's think step by step.
Step 1: For each requirement, find the configuration item, file, setting or resource it protects, and give it a short KDE name. Write one line per requirement in the form:
[<requirement ID>] protects <item> -> KDE: <KDE name>
Step 2: Group requirements that have the same KDE name.
Step 3: Write the line 'Answer:' followed by the grouped result.
The answer must follow this rule: Output ONLY YAML, as a list where each item has a 'name' (a short KDE name of 1-4 words) and 'requirements' (a list of the requirement IDs in square brackets that map to that KDE). Every requirement ID must be used. Do not add any other text. Use exactly this structure:
- name: <KDE name>
  requirements:
    - "<requirement ID>"
    - "<requirement ID>"

Requirements:
{REQUIREMENTS}
```
