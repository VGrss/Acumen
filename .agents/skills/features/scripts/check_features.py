#!/usr/bin/env python3
"""Deterministic checker for the Acumen feature map (.acumen/features/).

Validates each feature file's layout, resolves every anchor it declares
(personas, entry points, proofs) against the repo, computes each feature's
proof status from evidence, and keeps the README index in sync.

Usage:
  python3 check_features.py [--root DIR] [--write] [--json]

  --root   Project root (default: current directory)
  --write  Regenerate the index block in .acumen/features/README.md
  --json   Print the full report as JSON instead of text

Exit codes:
  0  map is consistent (unproven features are reported, not failures)
  1  layout errors, anchor drift, or a stale index
  2  no feature map to check (missing, or only the legacy features.md)

Standard library only. Python 3.8+.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys

SECTIONS = ["Serves", "How users reach it", "What proves it works", "Gotchas"]
LIFECYCLES = {"planned", "shipping", "beta", "flagged", "deprecated"}
SECTION_KEYS = {
    "Serves": {"persona"},
    "How users reach it": {"route", "api", "nav", "command", "file", "other"},
    "What proves it works": {"test", "verify", "event", "metric"},
    "Gotchas": None,  # free text
}
INDEX_START = "<!-- acumen:feature-index:start -->"
INDEX_END = "<!-- acumen:feature-index:end -->"
ID_RE = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")
BULLET_RE = re.compile(r"^\s*[-*]\s+([A-Za-z]+):\s*(.*)$")
SKIP_DIRS = {
    ".git", "node_modules", ".acumen", ".agents", ".claude", ".cursor", "dist",
    "build", "out", ".next", ".nuxt", ".svelte-kit", "vendor", "venv", ".venv",
    "__pycache__", "coverage", ".turbo", ".cache", "target",
}
SKIP_EXT = {
    ".md", ".mdx", ".txt", ".rst", ".lock", ".png", ".jpg", ".jpeg", ".gif",
    ".webp", ".ico", ".svg", ".pdf", ".zip", ".gz", ".mp4", ".mov", ".webm",
    ".woff", ".woff2", ".ttf", ".otf", ".eot", ".map",
}
SKIP_NAMES = {"package-lock.json", "yarn.lock", "pnpm-lock.yaml", "bun.lockb"}
MAX_FILE_BYTES = 2_000_000


def slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


def literal(value: str) -> str:
    """`foo` — note  ->  foo ; plain value -> value."""
    m = re.search(r"`([^`]+)`", value)
    if m:
        return m.group(1).strip()
    return re.split(r"\s+[—–]\s+|\s+-\s+", value.strip(), maxsplit=1)[0].strip()


# ---------------------------------------------------------------- corpus

class Corpus:
    """Source files of the project, loaded once, searched many times."""

    def __init__(self, root: str):
        self.root = root
        self.paths = self._list_files()
        self._texts: list[str] | None = None

    def _list_files(self) -> list[str]:
        try:
            out = subprocess.run(
                ["git", "ls-files", "-co", "--exclude-standard"],
                cwd=self.root, capture_output=True, text=True, check=True,
            ).stdout.splitlines()
            files = [p for p in out if p]
        except (OSError, subprocess.CalledProcessError):
            files = []
            for d, dirs, names in os.walk(self.root):
                dirs[:] = [x for x in dirs if x not in SKIP_DIRS]
                for n in names:
                    files.append(os.path.relpath(os.path.join(d, n), self.root))
        keep = []
        for p in files:
            parts = p.replace("\\", "/").split("/")
            if any(part in SKIP_DIRS for part in parts[:-1]):
                continue
            name = parts[-1]
            if name in SKIP_NAMES or os.path.splitext(name)[1].lower() in SKIP_EXT:
                continue
            keep.append(p.replace("\\", "/"))
        return keep

    @property
    def texts(self) -> list[str]:
        if self._texts is None:
            self._texts = []
            for p in self.paths:
                full = os.path.join(self.root, p)
                try:
                    if os.path.getsize(full) > MAX_FILE_BYTES:
                        continue
                    with open(full, "rb") as f:
                        raw = f.read()
                except OSError:
                    continue
                if b"\0" in raw[:8192]:
                    continue
                self._texts.append(raw.decode("utf-8", "replace"))
        return self._texts

    def has_substring(self, needle: str) -> bool:
        return any(needle in t for t in self.texts)

    def has_quoted(self, needle: str) -> bool:
        pat = re.compile(r"""(['"`])""" + re.escape(needle) + r"\1")
        return any(pat.search(t) for t in self.texts)

    def has_path_chain(self, segments: list[str]) -> bool:
        """True if some file path contains the segments as consecutive parts
        (directory or file stem), e.g. ['settings','billing'] matches
        app/settings/billing/page.tsx or pages/settings/billing.tsx."""
        n = len(segments)
        for p in self.paths:
            parts = p.lower().split("/")
            parts[-1] = os.path.splitext(parts[-1])[0]
            for i in range(len(parts) - n + 1):
                if parts[i:i + n] == segments:
                    return True
        return False


# ---------------------------------------------------------------- parsing

def parse_feature(path: str) -> dict:
    fid = os.path.splitext(os.path.basename(path))[0]
    with open(path, encoding="utf-8") as f:
        lines = f.read().splitlines()

    feat = {
        "id": fid, "file": os.path.basename(path), "title": None,
        "lifecycle": None, "owner": None, "sections": [],
        "bullets": {s: [] for s in SECTIONS}, "errors": [],
    }
    err = feat["errors"].append
    if not ID_RE.match(fid):
        err(f"file name '{fid}' is not a kebab-case feature ID")

    current = None
    has_paragraph = False
    for raw in lines:
        line = raw.rstrip()
        if not line.strip() or line.strip().startswith("<!--"):
            continue
        if line.startswith("# "):
            if feat["title"] is not None:
                err("more than one H1")
            feat["title"] = line[2:].strip()
            continue
        if line.startswith("## "):
            current = line[3:].strip()
            feat["sections"].append(current)
            continue
        if line.startswith("#"):
            continue
        if current is None:
            m = BULLET_RE.match(line)
            if m and m.group(1).lower() in ("lifecycle", "owner"):
                feat[m.group(1).lower()] = literal(m.group(2))
            elif feat["title"] is not None:
                has_paragraph = True
            continue
        if current in feat["bullets"]:
            m = BULLET_RE.match(line)
            allowed = SECTION_KEYS.get(current)
            if allowed is None:
                continue
            if not m:
                if re.match(r"^\s*[-*]\s+", line):
                    err(f"'{current}': bullet must be 'key: value' -> {line.strip()}")
                continue
            key = m.group(1).lower()
            if key not in allowed:
                err(f"'{current}': unknown key '{key}' (allowed: {', '.join(sorted(allowed))})")
                continue
            feat["bullets"][current].append((key, literal(m.group(2)), m.group(2).strip()))

    if feat["title"] is None:
        err("missing H1 title")
    if not has_paragraph:
        err("missing one-paragraph description under the H1")
    if feat["sections"] != SECTIONS:
        err(f"H2 sections must be exactly {SECTIONS} in order; found {feat['sections']}")
    if feat["lifecycle"] not in LIFECYCLES:
        err(f"'lifecycle:' must be one of {sorted(LIFECYCLES)}; found {feat['lifecycle']!r}")
    if not feat["owner"]:
        err("missing 'owner:' (use 'unowned' when nobody owns it)")

    serves = feat["bullets"]["Serves"]
    reach = feat["bullets"]["How users reach it"]
    proof = feat["bullets"]["What proves it works"]
    if not serves:
        err("'Serves' needs at least one 'persona:' bullet")
    if not reach:
        err("'How users reach it' needs at least one entry point")
    pkeys = {k for k, _, _ in proof}
    if not pkeys & {"test", "verify"}:
        err("'What proves it works' must declare 'test:' or 'verify:' (use 'none' if absent)")
    for k in ("event", "metric"):
        if k not in pkeys:
            err(f"'What proves it works' must declare '{k}:' (use 'none' if absent)")
    return feat


def persona_slugs(root: str) -> set[str] | None:
    path = os.path.join(root, ".acumen", "personas.md")
    if not os.path.exists(path):
        return None
    out = set()
    with open(path, encoding="utf-8") as f:
        for line in f:
            if line.startswith("## "):
                name = line[3:].strip()
                if slug(name) != "prioritization":
                    out.add(slug(name))
                    # "Weekly Reporter — runs the Monday report" -> also "weekly-reporter"
                    head = re.split(r"\s+[—–(:-]\s*", name, maxsplit=1)[0]
                    out.add(slug(head))
    return out


def read_text(root: str, rel: str) -> str | None:
    path = os.path.join(root, rel)
    if not os.path.exists(path):
        return None
    with open(path, encoding="utf-8") as f:
        return f.read()


# ---------------------------------------------------------------- checks

def route_found(corpus: Corpus, value: str) -> bool | None:
    static = re.split(r"[:\[{*]", value, maxsplit=1)[0].rstrip("/")
    if not static:
        return None  # "/" or fully dynamic: cannot be checked
    if corpus.has_substring(static):
        return True
    segments = [s.lower() for s in static.strip("/").split("/") if s]
    return corpus.has_path_chain(segments) if segments else None


def command_found(corpus: Corpus, value: str) -> bool | None:
    tokens = [t for t in value.split()[1:] if not re.match(r"^[<\[{-]", t)]
    if not tokens:
        return None
    return all(corpus.has_quoted(t) for t in tokens)


def check_feature(feat: dict, root: str, corpus: Corpus,
                  personas: set[str] | None, value_text: str | None) -> None:
    checks = []  # (section, key, value, result)  result: True/False/None

    def record(section, key, value, result):
        checks.append({"section": section, "key": key, "value": value, "found": result})

    resolved_personas = 0
    for key, val, _ in feat["bullets"]["Serves"]:
        ok = None if personas is None else slug(val) in personas
        resolved_personas += 1 if ok else 0
        record("Serves", key, val, ok)

    planned = feat["lifecycle"] == "planned"
    for key, val, _ in feat["bullets"]["How users reach it"]:
        if planned:
            ok = None  # not built yet: anchors resolve once it ships
        elif key == "file":
            ok = os.path.exists(os.path.join(root, val))
        elif key in ("route", "api"):
            ok = route_found(corpus, val)
        elif key == "nav":
            ok = corpus.has_substring(val)
        elif key == "command":
            ok = command_found(corpus, val)
        else:  # other
            ok = None
        record("How users reach it", key, val, ok)

    functional = False
    usage = False
    for key, val, _ in feat["bullets"]["What proves it works"]:
        if val.lower() == "none":
            record("What proves it works", key, "none", None)
            continue
        if planned and key != "metric":
            ok = None
        elif key in ("test", "verify"):
            ok = os.path.isfile(os.path.join(root, val))
            functional = functional or ok
        elif key == "event":
            ok = corpus.has_quoted(val)
            usage = usage or ok
        else:  # metric
            ok = None if value_text is None else val.lower() in value_text.lower()
        record("What proves it works", key, val, ok)

    if planned:
        status = "planned"
    elif functional and usage:
        status = "proven"
    elif functional:
        status = "tested"
    elif usage:
        status = "instrumented"
    else:
        status = "unproven"

    flags = []
    if any(c["found"] is False for c in checks):
        flags.append("drift")
    if personas is not None and resolved_personas == 0:
        flags.append("orphan")
    reach = [c for c in checks if c["section"] == "How users reach it"]
    if not planned and reach and not any(c["found"] for c in reach):
        flags.append("unanchored")
    metrics = [c for c in checks if c["key"] == "metric"]
    if not any(c["found"] for c in metrics):
        flags.append("unvalued")
    if (feat["owner"] or "").lower() == "unowned":
        flags.append("unowned")

    feat["checks"] = checks
    feat["status"] = status
    feat["flags"] = flags


# ---------------------------------------------------------------- index

def render_index(features: list[dict]) -> str:
    counts = {s: 0 for s in ("proven", "tested", "instrumented", "unproven", "planned")}
    rows = []
    for f in sorted(features, key=lambda x: x["id"]):
        status = f.get("status", "invalid")
        if status in counts:
            counts[status] += 1
        serves = ", ".join(v for k, v, _ in f["bullets"]["Serves"]) or "—"
        rows.append(
            f"| [{f['title'] or f['id']}]({f['file']}) | {f['lifecycle'] or '—'} | "
            f"{serves} | {status} | {', '.join(f.get('flags') or []) or '—'} |"
        )
    summary = (f"{len(features)} features · {counts['proven']} proven · "
               f"{counts['tested']} tested · {counts['instrumented']} instrumented · "
               f"{counts['unproven']} unproven"
               + (f" · {counts['planned']} planned" if counts["planned"] else ""))
    return "\n".join([
        INDEX_START,
        "<!-- Generated by check_features.py. Do not edit by hand; run it with --write. -->",
        "",
        summary,
        "",
        "| Feature | Lifecycle | Serves | Proof | Flags |",
        "|---------|-----------|--------|-------|-------|",
        *rows,
        "",
        INDEX_END,
    ])


README_SKELETON = """# Feature Map

_Last updated: {date}_

What exists, how users reach it, and what proves it works. One file per feature; this index is generated.

{index}

## Areas

## Gaps

## Decay watch
"""


def sync_index(fdir: str, features: list[dict], write: bool) -> str:
    """Returns 'ok', 'stale', 'missing', or 'written'."""
    path = os.path.join(fdir, "README.md")
    block = render_index(features)
    text = read_text(fdir, "README.md")
    if text is None or INDEX_START not in text or INDEX_END not in text:
        if not write:
            return "missing"
        if text is None:
            import datetime
            text = README_SKELETON.format(date=datetime.date.today().isoformat(), index=block)
        else:
            text = text.rstrip() + "\n\n" + block + "\n"
        with open(path, "w", encoding="utf-8") as f:
            f.write(text)
        return "written"
    start = text.index(INDEX_START)
    end = text.index(INDEX_END) + len(INDEX_END)
    if text[start:end] == block:
        return "ok"
    if not write:
        return "stale"
    with open(path, "w", encoding="utf-8") as f:
        f.write(text[:start] + block + text[end:])
    return "written"


# ---------------------------------------------------------------- main

def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--root", default=".")
    ap.add_argument("--write", action="store_true")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    root = os.path.abspath(args.root)
    fdir = os.path.join(root, ".acumen", "features")
    if not os.path.isdir(fdir):
        legacy = os.path.exists(os.path.join(root, ".acumen", "features.md"))
        msg = ("legacy .acumen/features.md found; run /features to migrate it to .acumen/features/"
               if legacy else "no feature map at .acumen/features/; run /features to create it")
        print(json.dumps({"error": msg}) if args.json else msg)
        return 2

    files = sorted(n for n in os.listdir(fdir) if n.endswith(".md") and n != "README.md")
    corpus = Corpus(root)
    personas = persona_slugs(root)
    value_text = read_text(root, os.path.join(".acumen", "value.md"))

    features = []
    for n in files:
        feat = parse_feature(os.path.join(fdir, n))
        check_feature(feat, root, corpus, personas, value_text)
        features.append(feat)

    titles = {}
    for f in features:
        if f["title"]:
            titles.setdefault(f["title"].lower(), []).append(f["file"])
    global_errors = [f"duplicate title in {', '.join(v)}" for v in titles.values() if len(v) > 1]

    index = sync_index(fdir, features, args.write)
    if index in ("stale", "missing"):
        global_errors.append(f"README index is {index}; run with --write to regenerate it")

    warnings = []
    if personas is None:
        warnings.append(".acumen/personas.md missing: persona references not checked")
    if value_text is None:
        warnings.append(".acumen/value.md missing: metric references not checked")
    if not files:
        warnings.append("feature map is empty")

    layout_errors = sum(len(f["errors"]) for f in features)
    drift = sum(1 for f in features if "drift" in f["flags"])
    failed = bool(layout_errors or drift or global_errors)

    if args.json:
        print(json.dumps({
            "root": root, "index": index, "ok": not failed,
            "errors": global_errors, "warnings": warnings,
            "features": [{
                "id": f["id"], "title": f["title"], "lifecycle": f["lifecycle"],
                "owner": f["owner"], "status": f["status"], "flags": f["flags"],
                "errors": f["errors"], "checks": f["checks"],
            } for f in features],
        }, indent=2))
        return 1 if failed else 0

    for f in features:
        print(f"{f['id']:<32} {f['status']:<13} {', '.join(f['flags']) or '—'}")
        for e in f["errors"]:
            print(f"    layout: {e}")
        for c in f["checks"]:
            if c["found"] is False:
                print(f"    drift:  {c['section']} → {c['key']}: {c['value']} not found")
    for e in global_errors:
        print(f"error: {e}")
    for w in warnings:
        print(f"warning: {w}")
    if index == "written":
        print("index: README.md regenerated")
    print(f"\n{len(features)} features · {layout_errors} layout errors · "
          f"{drift} with drift · {'FAIL' if failed else 'OK'}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
