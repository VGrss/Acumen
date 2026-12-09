#!/usr/bin/env python3
"""Deterministic checker for the Acumen feature map (.acumen/features/).

Features: validates each feature file's layout, resolves every anchor it
declares (personas, entry points, proofs) against the repo, and computes
each feature's proof status from evidence.

State machines (.acumen/features/states/): checks each lifecycle's graph
(reachability, dead ends, traps), evaluates its never/reach rules with the
shortest counterexample path, resolves state ids and anchors against the
code, and generates its Mermaid chart.

Keeps the README index in sync for both.

Usage:
  python3 check_features.py [--root DIR] [--write] [--json]

  --root   Project root (default: current directory)
  --write  Regenerate the README index and every state machine chart
  --json   Print the full report as JSON instead of text

Exit codes:
  0  map is consistent (unproven features are reported, not failures)
  1  layout errors, anchor drift, graph errors, broken rules, or stale blocks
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
from collections import deque

SECTIONS = ["Serves", "How users reach it", "What proves it works", "Gotchas"]
LIFECYCLES = {"planned", "shipping", "beta", "flagged", "deprecated"}
SECTION_KEYS = {
    "Serves": {"persona"},
    "How users reach it": {"route", "api", "nav", "command", "file", "other"},
    "What proves it works": {"test", "verify", "event", "metric"},
    "Gotchas": None,  # free text
}
MACHINE_SECTIONS = ["States", "Transitions", "Rules", "Chart"]
TABLE_HEADER = ["From", "To", "Trigger", "By", "Feature", "Anchor"]
ACTORS = {"user", "admin", "system", "time"}
STATE_TAGS = {"start", "end", "derived"}
RULE_KINDS = {"never", "reach"}
CHART_START = "<!-- acumen:state-chart:start -->"
CHART_END = "<!-- acumen:state-chart:end -->"
INDEX_START = "<!-- acumen:feature-index:start -->"
INDEX_END = "<!-- acumen:feature-index:end -->"
ID_RE = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")
BULLET_RE = re.compile(r"^\s*[-*]\s+([A-Za-z]+):\s*(.*)$")
STATE_RE = re.compile(
    r"^\s*[-*]\s+`([A-Za-z0-9_.:/-]+)`\s*(?:[—–-]\s*(.*?))?\s*((?:\[[a-z]+\]\s*)*)$")
META_RE = re.compile(r"^\s*[-*]\s+(owner|source):\s*(.*)$")
RULE_RE = re.compile(
    r"^\s*[-*]\s+([a-z]+):\s*`([^`]+?)\s*->\s*([^`]+?)`\s*(?:[—–-]\s*(.*))?$")
EMPTY = {"", "—", "-", "none"}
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


def untick(cell: str) -> str:
    m = re.search(r"`([^`]+)`", cell)
    return (m.group(1) if m else cell).strip()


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

    def has_anchor(self, needle: str) -> bool:
        """Quoted match, else whole-word match (handler and webhook names)."""
        if self.has_quoted(needle):
            return True
        pat = re.compile(r"(?<![A-Za-z0-9_])" + re.escape(needle) + r"(?![A-Za-z0-9_])")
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


# ---------------------------------------------------------------- state machines

def parse_machine(path: str) -> dict:
    mid = os.path.splitext(os.path.basename(path))[0]
    with open(path, encoding="utf-8") as f:
        text = f.read()
    m = {
        "id": mid, "file": os.path.basename(path), "path": path, "text": text,
        "title": None, "owner": None, "source": None, "sections": [],
        "states": {}, "order": [], "transitions": [], "rules": [], "errors": [],
    }
    err = m["errors"].append
    if not ID_RE.match(mid):
        err(f"file name '{mid}' is not a kebab-case state machine ID")

    # drop the generated block before parsing
    if CHART_START in text and CHART_END in text:
        text = text[:text.index(CHART_START)] + text[text.index(CHART_END) + len(CHART_END):]

    current = None
    has_paragraph = False
    header_seen = False
    for raw in text.splitlines():
        line = raw.rstrip()
        s = line.strip()
        if not s or s.startswith("<!--"):
            continue
        if line.startswith("# "):
            if m["title"] is not None:
                err("more than one H1")
            m["title"] = line[2:].strip()
            continue
        if line.startswith("## "):
            current = line[3:].strip()
            m["sections"].append(current)
            continue
        if line.startswith("#"):
            continue
        if current is None:
            mm = META_RE.match(line)
            if mm:
                m[mm.group(1)] = untick(mm.group(2))
            elif m["title"] is not None:
                has_paragraph = True
            continue
        if current == "States":
            sm = STATE_RE.match(line)
            if not sm:
                if s.startswith(("-", "*")):
                    err(f"States: expected '- `id` — label [start|end|derived]' -> {s}")
                continue
            sid, label = sm.group(1), (sm.group(2) or "").strip()
            tags = set(re.findall(r"\[([a-z]+)\]", sm.group(3) or ""))
            for t in tags - STATE_TAGS:
                err(f"States: unknown tag [{t}] on '{sid}'")
            if sid in m["states"]:
                err(f"States: duplicate state '{sid}'")
                continue
            if not label:
                err(f"States: '{sid}' needs a label in the user's words")
            m["states"][sid] = {"id": sid, "label": label or sid, "tags": tags}
            m["order"].append(sid)
        elif current == "Transitions":
            if not s.startswith("|"):
                continue
            cells = [c.strip() for c in s.strip("|").split("|")]
            if not header_seen:
                if cells != TABLE_HEADER:
                    err(f"Transitions: header must be {' | '.join(TABLE_HEADER)}; found {' | '.join(cells)}")
                header_seen = True
                continue
            if all(re.match(r"^:?-+:?$", c) for c in cells):
                continue
            if len(cells) != len(TABLE_HEADER):
                err(f"Transitions: row needs {len(TABLE_HEADER)} cells -> {s}")
                continue
            frm, to, trig, by, feat, anchor = (untick(c) for c in cells)
            m["transitions"].append({
                "from": frm, "to": to, "trigger": trig, "by": by.lower(),
                "feature": None if feat in EMPTY else feat,
                "anchor": None if anchor.lower() in EMPTY else anchor,
            })
        elif current == "Rules":
            rm = RULE_RE.match(line)
            if not rm:
                if s.startswith(("-", "*")):
                    err(f"Rules: expected '- never|reach: `a -> b` — why' -> {s}")
                continue
            kind = rm.group(1)
            if kind not in RULE_KINDS:
                err(f"Rules: unknown rule kind '{kind}' (allowed: never, reach)")
                continue
            m["rules"].append({"kind": kind, "from": rm.group(2).strip(),
                               "to": rm.group(3).strip(), "why": (rm.group(4) or "").strip()})

    if m["title"] is None:
        err("missing H1 title")
    if not has_paragraph:
        err("missing one-paragraph description under the H1")
    if not m["owner"]:
        err("missing 'owner:' (use 'unowned' when nobody owns it)")
    if m["sections"] != MACHINE_SECTIONS:
        err(f"H2 sections must be exactly {MACHINE_SECTIONS} in order; found {m['sections']}")
    if not header_seen:
        err("Transitions: missing table")
    return m


def bfs(adj: dict, start: str) -> dict:
    """Shortest-path predecessor map: node -> (prev_node, edge) ."""
    prev = {start: None}
    q = deque([start])
    while q:
        n = q.popleft()
        for e in adj.get(n, []):
            if e["to"] not in prev:
                prev[e["to"]] = (n, e)
                q.append(e["to"])
    return prev


def path_to(prev: dict, target: str) -> list:
    steps = []
    n = target
    while prev.get(n):
        p, e = prev[n]
        steps.append(e)
        n = p
    return list(reversed(steps))


def check_machine(m: dict, root: str, corpus: Corpus, feature_ids: set | None) -> None:
    err = m["errors"].append
    states = m["states"]
    starts = [s for s in m["order"] if "start" in states[s]["tags"]]
    ends = {s for s in m["order"] if "end" in states[s]["tags"]}
    if states and not starts:
        err("States: no state tagged [start]")

    # expand '*' and validate rows
    edges = []
    seen = set()
    for t in m["transitions"]:
        bad = False
        for k in ("from", "to"):
            if t[k] != "*" and t[k] not in states:
                err(f"Transitions: unknown state '{t[k]}' in {t['from']} -> {t['to']}")
                bad = True
        if t["to"] == "*":
            err("Transitions: '*' is only allowed in From")
            bad = True
        if t["by"] not in ACTORS:
            err(f"Transitions: By must be one of {sorted(ACTORS)}; found '{t['by']}'")
            bad = True
        if not t["trigger"] or t["trigger"] in EMPTY:
            err(f"Transitions: {t['from']} -> {t['to']} needs a trigger in the user's words")
            bad = True
        if bad:
            continue
        sources = [s for s in m["order"] if s not in ends and s != t["to"]] if t["from"] == "*" else [t["from"]]
        for src in sources:
            key = (src, t["to"], t["trigger"].lower())
            if key in seen:
                err(f"Transitions: duplicate {src} -> {t['to']} on '{t['trigger']}'")
                continue
            seen.add(key)
            edges.append(dict(t, **{"from": src, "wildcard": t["from"] == "*"}))
    m["edges"] = edges
    adj = {}
    for e in edges:
        adj.setdefault(e["from"], []).append(e)

    # structure
    graph = []  # problems found in the graph itself
    reachable = set()
    for s in starts:
        reachable |= set(bfs(adj, s))
    for s in m["order"]:
        if starts and s not in reachable:
            graph.append({"kind": "unreachable", "state": s,
                          "msg": f"'{s}' can't be reached from any start state"})
        out = adj.get(s, [])
        if s in ends and out:
            graph.append({"kind": "end-with-exit", "state": s,
                          "msg": f"'{s}' is tagged [end] but has transitions out"})
        if s not in ends and not out:
            graph.append({"kind": "dead-end", "state": s,
                          "msg": f"'{s}' has no way out and isn't tagged [end]"})
    # traps: can move, but can never reach an end state
    if ends:
        can_end = set(ends)
        changed = True
        while changed:
            changed = False
            for e in edges:
                if e["to"] in can_end and e["from"] not in can_end:
                    can_end.add(e["from"])
                    changed = True
        for s in m["order"]:
            if s not in can_end and adj.get(s) and s in reachable:
                graph.append({"kind": "trap", "state": s,
                              "msg": f"'{s}' can never reach an end state"})
    elif states:
        err("States: no state tagged [end]")
    m["graph"] = graph

    # waiting: user can't act from here (only system/time move it on)
    m["waiting"] = [s for s in m["order"] if adj.get(s)
                    and not any(e["by"] in ("user", "admin") for e in adj[s])]

    # rules
    results = []
    for r in m["rules"]:
        unknown = [x for x in (r["from"], r["to"]) if x not in states]
        if unknown:
            err(f"Rules: unknown state {', '.join(repr(u) for u in unknown)} in {r['kind']}: {r['from']} -> {r['to']}")
            continue
        prev = bfs(adj, r["from"])
        found = r["to"] in prev and r["to"] != r["from"] or (
            r["to"] == r["from"] and any(r["from"] in bfs(adj, e["to"]) for e in adj.get(r["from"], [])))
        if r["kind"] == "never":
            holds = not found
            witness = path_to(prev, r["to"]) if found else []
        else:
            holds = found
            witness = [] if found else None
        results.append(dict(r, holds=holds, path=witness))
    m["results"] = results

    # anchors
    drift = []
    for s in m["order"]:
        if "derived" not in states[s]["tags"] and not corpus.has_quoted(s):
            drift.append(f"state '{s}' not found as a quoted string in code (tag it [derived] if it isn't stored)")
    for e in m["transitions"]:
        if e["anchor"] and not corpus.has_anchor(e["anchor"]):
            drift.append(f"anchor '{e['anchor']}' ({e['from']} -> {e['to']}) not found in code")
    if m["source"] and not os.path.exists(os.path.join(root, m["source"])):
        drift.append(f"source '{m['source']}' does not exist")
    if feature_ids is not None:
        for e in m["transitions"]:
            if e["feature"] and e["feature"] not in feature_ids:
                drift.append(f"feature '{e['feature']}' ({e['from']} -> {e['to']}) has no feature file")
    m["drift"] = drift
    m["unanchored"] = sum(1 for e in m["transitions"] if not e["anchor"])

    flags = []
    if any(not r["holds"] for r in results):
        flags.append("rule-broken")
    for kind in ("unreachable", "dead-end", "trap", "end-with-exit"):
        if any(g["kind"] == kind for g in graph):
            flags.append(kind)
    if drift:
        flags.append("drift")
    if m["unanchored"]:
        flags.append("unanchored")
    if not m["rules"]:
        flags.append("no-rules")
    if (m["owner"] or "").lower() == "unowned":
        flags.append("unowned")
    m["flags"] = flags



# ---------------------------------------------------------------- index

def render_index(features: list[dict], machines: list[dict]) -> str:
    counts = {s: 0 for s in ("proven", "tested", "instrumented", "unproven", "planned")}
    rows = []
    for f in sorted(features, key=lambda x: x["id"]):
        status = f.get("status", "invalid")
        if status in counts:
            counts[status] += 1
        serves = ", ".join(v for k, v, _ in f["bullets"]["Serves"]) or "—"
        row = (f"| [{f['title'] or f['id']}]({f['file']}) | {f['lifecycle'] or '—'} | "
               f"{serves} | {status} | ")
        if machines:
            used = [m["id"] for m in machines
                    if any(t["feature"] == f["id"] for t in m["transitions"])]
            row += f"{', '.join(used) or '—'} | "
        rows.append(row + f"{', '.join(f.get('flags') or []) or '—'} |")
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
        "| Feature | Lifecycle | Serves | Proof | State machines | Flags |" if machines
        else "| Feature | Lifecycle | Serves | Proof | Flags |",
        "|---------|-----------|--------|-------|----------------|-------|" if machines
        else "|---------|-----------|--------|-------|-------|",
        *rows,
        *machine_index(machines),
        "",
        INDEX_END,
    ])


def machine_index(machines: list[dict]) -> list[str]:
    if not machines:
        return []
    rows = []
    for m in sorted(machines, key=lambda x: x["id"]):
        res = m.get("results", [])
        held = sum(1 for r in res if r["holds"])
        rows.append(
            f"| [{m['title'] or m['id']}](states/{m['file']}) | {len(m['states'])} | "
            f"{len(m.get('edges', []))} | {held}/{len(res)} | {', '.join(m.get('flags') or []) or '—'} |")
    return ["", "**State machines**", "",
            "| Machine | States | Transitions | Rules holding | Flags |",
            "|---------|--------|-------------|---------------|-------|", *rows]


README_SKELETON = """# Feature Map

_Last updated: {date}_

What exists, how users reach it, and what proves it works. One file per feature, plus the state machines behind them in `states/`. This index is generated.

{index}

## Areas

## Gaps

## Decay watch
"""


def sync_index(fdir: str, features: list[dict], machines: list[dict], write: bool) -> str:
    """Returns 'ok', 'stale', 'missing', or 'written'."""
    path = os.path.join(fdir, "README.md")
    block = render_index(features, machines)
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


def mermaid_label(text: str) -> str:
    return text.replace('"', "'").replace(":", " -").replace(";", ",")


def describe_path(m: dict, steps: list, start: str) -> str:
    st = m["states"]
    out = [st[start]["label"]]
    for e in steps:
        who = "" if e["by"] == "user" else f" ({e['by']})"
        out.append(f"*{e['trigger']}*{who} → {st[e['to']]['label']}")
    return " → ".join(out)


def render_chart(m: dict) -> str:
    st = m["states"]
    alias = {s: f"s{i}" for i, s in enumerate(m["order"])}
    broken_states = set()
    for r in m.get("results", []):
        if not r["holds"] and r["kind"] == "never":
            broken_states.add(r["to"])
    problem_states = {g["state"] for g in m.get("graph", [])}

    lines = ["```mermaid", "stateDiagram-v2"]
    for s in m["order"]:
        lines.append(f'    state "{mermaid_label(st[s]["label"])}" as {alias[s]}')
    for s in m["order"]:
        if "start" in st[s]["tags"]:
            lines.append(f"    [*] --> {alias[s]}")
    # merge wildcard rows into one note-like arrow per source would clutter; keep explicit
    for e in m.get("edges", []):
        who = "" if e["by"] == "user" else f" ({e['by']})"
        lines.append(f"    {alias[e['from']]} --> {alias[e['to']]}: {mermaid_label(e['trigger'])}{who}")
    for s in m["order"]:
        if "end" in st[s]["tags"]:
            lines.append(f"    {alias[s]} --> [*]")
    if broken_states:
        lines.append("    classDef broken fill:#fde2e2,stroke:#c0392b,color:#7b1d12")
        lines.append("    class " + ",".join(alias[s] for s in m["order"] if s in broken_states) + " broken")
    if problem_states - broken_states:
        lines.append("    classDef problem fill:#fff4d6,stroke:#b7791f,color:#5f4100")
        lines.append("    class " + ",".join(alias[s] for s in m["order"] if s in problem_states - broken_states) + " problem")
    lines.append("```")

    # happy paths: shortest path from each start to each end
    paths = []
    adj = {}
    for e in m.get("edges", []):
        adj.setdefault(e["from"], []).append(e)
    for s in m["order"]:
        if "start" not in st[s]["tags"]:
            continue
        prev = bfs(adj, s)
        for t in m["order"]:
            if "end" in st[t]["tags"] and t in prev:
                paths.append(f"- {describe_path(m, path_to(prev, t), s)}")

    rules = []
    for r in m.get("results", []):
        mark = "holds" if r["holds"] else "**BROKEN**"
        line = f"- {r['kind']}: `{r['from']} -> {r['to']}`: {mark}"
        if not r["holds"] and r["path"]:
            line += f". Path: {describe_path(m, r['path'], r['from'])}"
        rules.append(line)

    problems = [f"- {g['kind']}: {g['msg']}" for g in m.get("graph", [])]
    waiting = [f"- {st[s]['label']} (`{s}`)" for s in m.get("waiting", [])]

    parts = [CHART_START,
             "<!-- Generated by check_features.py. Do not edit by hand; run it with --write. -->",
             "", *lines, "", "**Shortest paths, start to end**", "", *(paths or ["- none"])]
    if rules:
        parts += ["", "**Rules**", "", *rules]
    if problems:
        parts += ["", "**Graph problems**", "", *problems]
    if waiting:
        parts += ["", "**Waiting on the system** (no user or admin action moves these on)", "", *waiting]
    parts += ["", CHART_END]
    return "\n".join(parts)


def sync_block(path: str, text: str, start: str, end: str, block: str,
               write: bool, append_under: str | None = None) -> str:
    if start in text and end in text:
        a, b = text.index(start), text.index(end) + len(end)
        if text[a:b] == block:
            return "ok"
        if not write:
            return "stale"
        new = text[:a] + block + text[b:]
    else:
        if not write:
            return "missing"
        new = text.rstrip() + "\n\n" + block + "\n"
    with open(path, "w", encoding="utf-8") as f:
        f.write(new)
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

    machines = []
    sdir = os.path.join(fdir, "states")
    if os.path.isdir(sdir):
        feature_ids = {f["id"] for f in features}
        for n in sorted(x for x in os.listdir(sdir) if x.endswith(".md") and x != "README.md"):
            m = parse_machine(os.path.join(sdir, n))
            if not m["errors"]:
                check_machine(m, root, corpus, feature_ids)
            else:
                m.update(edges=[], graph=[], results=[], drift=[], waiting=[],
                         flags=["invalid"], unanchored=0)
            m["chart"] = "invalid" if m["errors"] else sync_block(
                m["path"], m["text"], CHART_START, CHART_END, render_chart(m), args.write)
            machines.append(m)

    titles = {}
    for f in features:
        if f["title"]:
            titles.setdefault(f["title"].lower(), []).append(f["file"])
    global_errors = [f"duplicate title in {', '.join(v)}" for v in titles.values() if len(v) > 1]

    index = sync_index(fdir, features, machines, args.write)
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
    def machine_failed(m):
        return bool(m["errors"] or m["drift"] or m["graph"]
                    or any(not r["holds"] for r in m["results"])
                    or m["chart"] in ("stale", "missing"))
    machines_failed = sum(1 for m in machines if machine_failed(m))
    failed = bool(layout_errors or drift or global_errors or machines_failed)

    if args.json:
        print(json.dumps({
            "root": root, "index": index, "ok": not failed,
            "errors": global_errors, "warnings": warnings,
            "features": [{
                "id": f["id"], "title": f["title"], "lifecycle": f["lifecycle"],
                "owner": f["owner"], "status": f["status"], "flags": f["flags"],
                "errors": f["errors"], "checks": f["checks"],
            } for f in features],
            "state_machines": [{
                "id": m["id"], "title": m["title"], "owner": m["owner"],
                "states": len(m["states"]), "transitions": len(m["edges"]),
                "flags": m["flags"], "errors": m["errors"], "graph": m["graph"],
                "drift": m["drift"], "waiting": m["waiting"], "chart": m["chart"],
                "rules": [dict({k: v for k, v in r.items() if k != "path"},
                               path=[{"from": e["from"], "to": e["to"], "trigger": e["trigger"],
                                      "by": e["by"]} for e in r["path"] or []])
                          for r in m["results"]],
            } for m in machines],
        }, indent=2))
        return 1 if failed else 0

    for f in features:
        print(f"{f['id']:<32} {f['status']:<13} {', '.join(f['flags']) or '—'}")
        for e in f["errors"]:
            print(f"    layout: {e}")
        for c in f["checks"]:
            if c["found"] is False:
                print(f"    drift:  {c['section']} → {c['key']}: {c['value']} not found")
    if machines:
        print()
    for m in machines:
        print(f"states/{m['id']:<25} {len(m['states'])} states · {len(m['edges'])} transitions · "
              f"{', '.join(m['flags']) or 'ok'}")
        for e in m["errors"]:
            print(f"    layout: {e}")
        for g in m["graph"]:
            print(f"    graph:  {g['msg']}")
        for r in m["results"]:
            if not r["holds"]:
                via = ""
                if r["path"]:
                    via = " via " + " → ".join(f"{e['from']} -[{e['trigger']}]-> {e['to']}" for e in r["path"])
                print(f"    rule:   {r['kind']}: {r['from']} -> {r['to']} BROKEN{via}")
        for d in m["drift"]:
            print(f"    drift:  {d}")
        if m["chart"] in ("stale", "missing"):
            print(f"    chart:  {m['chart']}; run with --write")
        elif m["chart"] == "written":
            print("    chart:  regenerated")
    for e in global_errors:
        print(f"error: {e}")
    for w in warnings:
        print(f"warning: {w}")
    if index == "written":
        print("index: README.md regenerated")
    print(f"\n{len(features)} features · {layout_errors} layout errors · "
          f"{drift} with drift"
          + (f" · {len(machines)} state machines, {machines_failed} failing" if machines else "")
          + f" · {'FAIL' if failed else 'OK'}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
