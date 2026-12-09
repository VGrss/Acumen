#!/usr/bin/env python3
"""Lint the Acumen skills repo itself. Run from the repo root; exit 1 on any error.

- frontmatter: name matches the folder, description present, user-invocable set
  (every skill except product-thinking)
- word budget: each SKILL.md at most WORD_BUDGET words (move detail to reference/)
- distribution: .agents/skills is an exact copy of source/skills; every
  .claude/skills entry is a symlink to ../../.agents/skills/<name>
- context paths: every `.acumen/...` path a skill mentions is a known context file
- docs: every user-invocable skill appears in README's command table and in
  CLAUDE.md's Skill layers
"""
import filecmp
import os
import re
import sys

WORD_BUDGET = 1500
ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
SRC = os.path.join(ROOT, "source", "skills")
CORE = "product-thinking"
KNOWN_CONTEXT = (
    ".acumen.md", ".acumen/", ".acumen/personas.md", ".acumen/competitors.md",
    ".acumen/value.md", ".acumen/value-chain.md", ".acumen/sources.md",
    ".acumen/features/", ".acumen/features.md", ".acumen/reports/",
)


def frontmatter(text):
    m = re.match(r"^---\n(.*?)\n---\n", text, re.S)
    return dict(re.findall(r"^([a-z-]+):\s*(.+)$", m.group(1), re.M)) if m else None


def diff_trees(a, b, errors, rel=""):
    cmp = filecmp.dircmp(a, b, ignore=[".DS_Store", "__pycache__"])
    for n in cmp.left_only:
        errors.append(f"distribution: .agents/skills/{rel}{n} missing (copy source/skills)")
    for n in cmp.right_only:
        errors.append(f"distribution: .agents/skills/{rel}{n} not in source/skills")
    for n in cmp.common_files:
        if not filecmp.cmp(os.path.join(a, n), os.path.join(b, n), shallow=False):
            errors.append(f"distribution: .agents/skills/{rel}{n} differs from source/skills")
    for d in cmp.common_dirs:
        diff_trees(os.path.join(a, d), os.path.join(b, d), errors, f"{rel}{d}/")


def main():
    errors = []
    skills = sorted(d for d in os.listdir(SRC) if os.path.isfile(os.path.join(SRC, d, "SKILL.md")))
    invocable = []
    for name in skills:
        with open(os.path.join(SRC, name, "SKILL.md"), encoding="utf-8") as f:
            text = f.read()
        fm = frontmatter(text)
        if fm is None:
            errors.append(f"{name}: missing YAML frontmatter")
            continue
        if fm.get("name") != name:
            errors.append(f"{name}: frontmatter name is {fm.get('name')!r}")
        if not fm.get("description"):
            errors.append(f"{name}: missing description")
        if name != CORE:
            if fm.get("user-invocable") != "true":
                errors.append(f"{name}: user-invocable: true is required")
            invocable.append(name)
        n_words = len(text.split())
        if n_words > WORD_BUDGET:
            errors.append(f"{name}: {n_words} words; budget is {WORD_BUDGET} (move detail to reference/)")
        for path in re.findall(r"\.acumen(?:\.md|/[A-Za-z0-9_./<>\[\]-]*)", text):
            path = path.rstrip(".")
            if not any(path == k or (k.endswith("/") and path.startswith(k)) for k in KNOWN_CONTEXT):
                errors.append(f"{name}: unknown context path {path}")

    agents = os.path.join(ROOT, ".agents", "skills")
    if os.path.isdir(agents):
        diff_trees(SRC, agents, errors)
    claude = os.path.join(ROOT, ".claude", "skills")
    for name in skills:
        link = os.path.join(claude, name)
        if not os.path.islink(link) or os.readlink(link) != f"../../.agents/skills/{name}":
            errors.append(f"distribution: .claude/skills/{name} must link to ../../.agents/skills/{name}")
    for entry in os.listdir(claude) if os.path.isdir(claude) else []:
        path = os.path.join(claude, entry)
        # third-party skills may live here too; only links into .agents are ours
        if entry not in skills and os.path.islink(path) and "/.agents/skills/" in "/" + os.readlink(path):
            errors.append(f"distribution: .claude/skills/{entry} has no skill in source/skills")

    with open(os.path.join(ROOT, "README.md"), encoding="utf-8") as f:
        readme = f.read()
    with open(os.path.join(ROOT, "CLAUDE.md"), encoding="utf-8") as f:
        claude_md = f.read()
    layers = claude_md.split("## Skill layers", 1)[-1]
    for name in invocable:
        if not re.search(r"^\| `/%s` \|" % re.escape(name), readme, re.M):
            errors.append(f"README: no command table row for /{name}")
        if f"`/{name}`" not in layers:
            errors.append(f"CLAUDE.md: /{name} missing from Skill layers")

    for e in errors:
        print(e)
    print(f"{len(skills)} skills · {len(errors)} errors · {'FAIL' if errors else 'OK'}")
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
