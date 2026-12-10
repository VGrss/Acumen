#!/usr/bin/env python3
"""acumen: deterministic checks for Acumen product context and artifacts.

Commands:
  context            What context exists, how fresh it is, and its health
  check  [--write]   Validate every .acumen/ file and its cross-references:
                     features, state machines, personas, value, value chain.
                     --write regenerates generated blocks (indexes, charts)
  lint FILE          Mechanical rules for an artifact (increment, critique,
                     report) plus the mechanical slop tells

Common flags: --root DIR (default: cwd), --json.

Exit codes: 0 clean · 1 findings (errors) · 2 nothing to check / bad input.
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
                  personas: set[str] | None, metric_ids: set[str] | None) -> None:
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
            ok = None if metric_ids is None else val in metric_ids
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
        "<!-- Generated by acumen.py. Do not edit by hand; run `acumen.py check --write`. -->",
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
             "<!-- Generated by acumen.py. Do not edit by hand; run `acumen.py check --write`. -->",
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



# ---------------------------------------------------------------- markdown helpers

def strip_fences(text: str) -> list[tuple[int, str, bool]]:
    """(line_no, line, in_code) for every line."""
    out, fence = [], False
    for n, line in enumerate(text.splitlines(), 1):
        if line.strip().startswith("```"):
            fence = not fence
            out.append((n, line, True))
            continue
        out.append((n, line, fence))
    return out


def sections(text: str, level: int = 2) -> list[dict]:
    """Headings of exactly `level`, each with its body lines (code-aware)."""
    out, cur = [], None
    prefix = "#" * level + " "
    for n, line, code in strip_fences(text):
        if not code and line.startswith(prefix):
            cur = {"title": line[len(prefix):].strip(), "line": n, "body": []}
            out.append(cur)
        elif not code and level > 1 and re.match(r"^#{1,%d} " % (level - 1), line):
            cur = None
        elif cur is not None:
            cur["body"].append((n, line, code))
    return out


def md_tables(lines: list) -> list[dict]:
    """Tables in a list of (line_no, line, code) tuples."""
    out, i = [], 0
    while i < len(lines):
        n, line, code = lines[i]
        s = line.strip()
        if (not code and s.startswith("|") and i + 1 < len(lines)
                and re.match(r"^\|\s*:?-+", lines[i + 1][1].strip())):
            header = [c.strip() for c in s.strip("|").split("|")]
            rows, j = [], i + 2
            while j < len(lines) and lines[j][1].strip().startswith("|"):
                rows.append({"cells": [c.strip() for c in lines[j][1].strip().strip("|").split("|")],
                             "line": lines[j][0]})
                j += 1
            out.append({"header": header, "rows": rows, "line": n})
            i = j
        else:
            i += 1
    return out


def section(text: str, name: str, level: int = 2) -> dict | None:
    for s in sections(text, level):
        if slug(s["title"]) == slug(name):
            return s
    return None


def persona_match(name: str, slugs: set) -> bool:
    head = re.split(r"\s+[—–(:-]\s*", name.strip(), maxsplit=1)[0]
    return slug(name) in slugs or slug(head) in slugs


# ---------------------------------------------------------------- context files

PERSONA_FIELDS = ["Job", "Context", "Behavior", "Pain", "Success", "Trigger",
                  "Value sensitivity", "Feedback signal"]
YES = {"yes", "y", "true", "✓", "✅"}
NO = {"no", "n", "false", "✗", "❌"}


def yn(v: str):
    v = v.strip().strip("*").lower()
    return True if v in YES else False if v in NO else None


def computed_confidence(claimed, metric, data, trend) -> str:
    if claimed is not True:
        return "Unknown"
    if metric is not True or data is False:
        return "Assumed"
    if data is True and trend is True:
        return "Proven"
    return "Likely"


def check_personas(root: str) -> dict | None:
    text = read_text(root, os.path.join(".acumen", "personas.md"))
    if text is None:
        return None
    errors = []
    secs = sections(text)
    personas = [s for s in secs if slug(s["title"]) != "prioritization"]
    if len(personas) > 5:
        errors.append(f"{len(personas)} personas; the limit is 5 (prioritize)")
    if not any(slug(s["title"]) == "prioritization" for s in secs):
        errors.append("missing '## Prioritization' section")
    seen = set()
    for p in personas:
        if slug(p["title"]) in seen:
            errors.append(f"line {p['line']}: duplicate persona '{p['title']}'")
        seen.add(slug(p["title"]))
        body = "\n".join(l for _, l, _ in p["body"])
        for f in PERSONA_FIELDS:
            if not re.search(r"^\s*[-*]\s+\*\*%s:?\*\*\s*:?" % re.escape(f), body, re.M | re.I):
                errors.append(f"line {p['line']}: persona '{p['title']}' missing **{f}**")
    return {"file": "personas.md", "count": len(personas), "errors": errors, "warnings": []}


def metric_registry(root: str) -> tuple[dict | None, list]:
    """Returns ({id: row}, errors) or (None, []) when value.md has no registry."""
    text = read_text(root, os.path.join(".acumen", "value.md"))
    if text is None:
        return None, []
    sec = section(text, "Metrics")
    if sec is None:
        return None, []
    errors, reg = [], {}
    tables = [t for t in md_tables(sec["body"])
              if [h.lower() for h in t["header"][:4]] == ["id", "metric", "source", "event"]]
    if not tables:
        return {}, [f"line {sec['line']}: '## Metrics' needs a table: ID | Metric | Source | Event"]
    for r in tables[0]["rows"]:
        c = r["cells"] + [""] * 4
        mid = untick(c[0])
        if not ID_RE.match(mid):
            errors.append(f"line {r['line']}: metric ID '{mid}' must be kebab-case in backticks")
            continue
        if mid in reg:
            errors.append(f"line {r['line']}: duplicate metric ID '{mid}'")
            continue
        reg[mid] = {"id": mid, "name": c[1], "source": c[2], "event": c[3], "line": r["line"]}
    return reg, errors


def check_value(root: str, personas: set | None, corpus: Corpus,
                registry: dict | None, reg_errors: list) -> dict | None:
    text = read_text(root, os.path.join(".acumen", "value.md"))
    if text is None:
        return None
    errors, warnings = list(reg_errors), []
    if registry is None:
        warnings.append("no '## Metrics' registry: metric references are not checked (run /value)")
        return {"file": "value.md", "count": 0, "errors": errors, "warnings": warnings}
    sources_text = (read_text(root, os.path.join(".acumen", "sources.md")) or "").lower()
    for m in registry.values():
        src = untick(m["source"])
        if src.lower() not in EMPTY and sources_text and src.lower() not in sources_text:
            errors.append(f"line {m['line']}: metric '{m['id']}' source '{src}' is not in sources.md")
        ev = m["event"]
        if "`" in ev and untick(ev).lower() not in EMPTY and not corpus.has_quoted(untick(ev)):
            errors.append(f"line {m['line']}: metric '{m['id']}' event '{untick(ev)}' not found in code")

    used = set()
    lines = strip_fences(text)
    for n, line, code in lines:
        if code:
            continue
        mm = re.search(r"\*\*(Metric|North star proxy)\*\*\s*:\s*(.*)$", line)
        if mm:
            ref = mm.group(2).strip()
            if "`" not in ref:
                errors.append(f"line {n}: {mm.group(1)} must reference a metric ID in backticks")
            else:
                mid = untick(ref)
                used.add(mid)
                if mid not in registry:
                    errors.append(f"line {n}: metric '{mid}' is not in the Metrics registry")
    for t in md_tables(lines):
        h = [x.lower() for x in t["header"]]
        if h[:2] == ["metric", "what it signals"]:
            for r in t["rows"]:
                cell = r["cells"][0]
                if "`" not in cell:
                    errors.append(f"line {r['line']}: leading metric must be a registry ID in backticks")
                    continue
                used.add(untick(cell))
                if untick(cell) not in registry:
                    errors.append(f"line {r['line']}: metric '{untick(cell)}' is not in the Metrics registry")
        if h[:1] == ["persona"] and "confidence" in h:
            idx = {k: h.index(k) for k in ("value claimed", "metric exists", "data available",
                                             "trend healthy", "confidence") if k in h}
            if len(idx) < 5:
                errors.append(f"line {t['line']}: confidence matrix needs Value Claimed, Metric Exists, "
                              "Data Available, Trend Healthy, Confidence")
                continue
            for r in t["rows"]:
                c = r["cells"] + [""] * len(h)
                if personas is not None and not persona_match(c[0], personas):
                    errors.append(f"line {r['line']}: persona '{c[0]}' is not in personas.md")
                want = computed_confidence(*(yn(c[idx[k]]) for k in
                                             ("value claimed", "metric exists", "data available", "trend healthy")))
                got = c[idx["confidence"]].strip("* ")
                if got != want:
                    errors.append(f"line {r['line']}: '{c[0]}' confidence is '{got}', the columns compute '{want}'")
    vbp = section(text, "Value by Persona")
    if vbp and personas is not None:
        for n, line, code in vbp["body"]:
            if line.startswith("### ") and not persona_match(line[4:], personas):
                errors.append(f"line {n}: persona '{line[4:].strip()}' is not in personas.md")
    for mid in sorted(set(registry) - used):
        warnings.append(f"metric '{mid}' is defined but not used in value.md")
    return {"file": "value.md", "count": len(registry), "errors": errors, "warnings": warnings}


def check_value_chain(root: str, personas: set | None) -> dict | None:
    text = read_text(root, os.path.join(".acumen", "value-chain.md"))
    if text is None:
        return None
    errors = []
    for t in md_tables(strip_fences(text)):
        h = [x.lower() for x in t["header"]]
        if "persona(s) involved" not in h:
            continue
        pi, ri = h.index("persona(s) involved"), (h.index("our role") if "our role" in h else None)
        for r in t["rows"]:
            c = r["cells"] + [""] * len(h)
            if personas is not None:
                for name in re.split(r",|/|&|\band\b", c[pi]):
                    name = name.strip()
                    if name and name.lower() not in EMPTY | {"all"} and not persona_match(name, personas):
                        errors.append(f"line {r['line']}: persona '{name}' is not in personas.md")
            if ri is not None and c[ri].strip("* ") not in ("Own", "Assist", "None"):
                errors.append(f"line {r['line']}: Our role must be Own, Assist, or None; found '{c[ri]}'")
    return {"file": "value-chain.md", "count": None, "errors": errors, "warnings": []}


# ---------------------------------------------------------------- check

def run_check(root: str, write: bool) -> dict:
    corpus = Corpus(root)
    personas = persona_slugs(root)
    registry, reg_errors = metric_registry(root)
    metric_ids = set(registry) if registry is not None else None
    files = [r for r in (check_personas(root),
                         check_value(root, personas, corpus, registry, reg_errors),
                         check_value_chain(root, personas)) if r]
    warnings, errors = [], []

    fdir = os.path.join(root, ".acumen", "features")
    features, machines, index = None, [], None
    if os.path.isdir(fdir):
        features = []
        for n in sorted(x for x in os.listdir(fdir) if x.endswith(".md") and x != "README.md"):
            feat = parse_feature(os.path.join(fdir, n))
            check_feature(feat, root, corpus, personas, metric_ids)
            features.append(feat)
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
                    m["path"], m["text"], CHART_START, CHART_END, render_chart(m), write)
                machines.append(m)
        titles = {}
        for f in features:
            if f["title"]:
                titles.setdefault(f["title"].lower(), []).append(f["file"])
        errors += [f"features: duplicate title in {', '.join(v)}" for v in titles.values() if len(v) > 1]
        index = sync_index(fdir, features, machines, write)
        if index in ("stale", "missing"):
            errors.append(f"features: README index is {index}; run `acumen.py check --write`")
    elif os.path.exists(os.path.join(root, ".acumen", "features.md")):
        warnings.append("legacy .acumen/features.md: run /features to migrate it to .acumen/features/")
    if personas is None and features:
        warnings.append("personas.md missing: persona references not checked")

    def machine_failed(m):
        return bool(m["errors"] or m["drift"] or m["graph"]
                    or any(not r["holds"] for r in m["results"])
                    or m["chart"] in ("stale", "missing"))
    failed = bool(errors
                  or any(f["errors"] or "drift" in f["flags"] for f in features or [])
                  or any(machine_failed(m) for m in machines)
                  or any(r["errors"] for r in files))
    return {"root": root, "ok": not failed, "errors": errors, "warnings": warnings,
            "files": files, "features": features, "machines": machines, "index": index,
            "machine_failed": machine_failed}


def feature_summary(features: list | None, machines: list) -> str:
    if features is None:
        return ""
    c = {}
    for f in features:
        c[f["status"]] = c.get(f["status"], 0) + 1
    parts = [f"{len(features)} features"] + [f"{c[k]} {k}" for k in
                                             ("proven", "tested", "instrumented", "unproven", "planned") if c.get(k)]
    if machines:
        broken = sum(1 for m in machines for r in m["results"] if not r["holds"])
        parts.append(f"{len(machines)} state machines" + (f" ({broken} rules broken)" if broken else ""))
    return " · ".join(parts)


def print_check(rep: dict) -> None:
    for r in rep["files"]:
        status = "FAIL" if r["errors"] else "ok"
        count = f" · {r['count']}" if r.get("count") is not None else ""
        print(f"{r['file']:<32} {status}{count}")
        for e in r["errors"]:
            print(f"    {e}")
        for w in r["warnings"]:
            print(f"    warning: {w}")
    if rep["features"] is not None:
        print(f"\nfeatures/  {feature_summary(rep['features'], rep['machines'])}")
        for f in rep["features"]:
            if f["errors"] or f["flags"]:
                print(f"  {f['id']:<30} {f['status']:<13} {', '.join(f['flags']) or '—'}")
            for e in f["errors"]:
                print(f"      layout: {e}")
            for c in f["checks"]:
                if c["found"] is False:
                    print(f"      drift:  {c['section']} → {c['key']}: {c['value']} not found")
        for m in rep["machines"]:
            print(f"  states/{m['id']:<23} {len(m['states'])} states · {len(m['edges'])} transitions · "
                  f"{', '.join(m['flags']) or 'ok'}")
            for e in m["errors"]:
                print(f"      layout: {e}")
            for g in m["graph"]:
                print(f"      graph:  {g['msg']}")
            for r in m["results"]:
                if not r["holds"]:
                    via = " via " + " → ".join(f"{e['from']} -[{e['trigger']}]-> {e['to']}"
                                               for e in r["path"]) if r["path"] else ""
                    print(f"      rule:   {r['kind']}: {r['from']} -> {r['to']} BROKEN{via}")
            for d in m["drift"]:
                print(f"      drift:  {d}")
            if m["chart"] in ("stale", "missing"):
                print(f"      chart:  {m['chart']}; run with --write")
        if rep["index"] == "written":
            print("  index regenerated")
    for e in rep["errors"]:
        print(f"error: {e}")
    for w in rep["warnings"]:
        print(f"warning: {w}")
    print(f"\n{'OK' if rep['ok'] else 'FAIL'}")


def check_json(rep: dict) -> dict:
    return {
        "root": rep["root"], "ok": rep["ok"], "errors": rep["errors"], "warnings": rep["warnings"],
        "files": rep["files"], "index": rep["index"],
        "features": None if rep["features"] is None else [{
            "id": f["id"], "title": f["title"], "lifecycle": f["lifecycle"], "owner": f["owner"],
            "status": f["status"], "flags": f["flags"], "errors": f["errors"], "checks": f["checks"],
        } for f in rep["features"]],
        "state_machines": [{
            "id": m["id"], "title": m["title"], "owner": m["owner"],
            "states": len(m["states"]), "transitions": len(m["edges"]),
            "flags": m["flags"], "errors": m["errors"], "graph": m["graph"],
            "drift": m["drift"], "waiting": m["waiting"], "chart": m["chart"],
            "rules": [dict({k: v for k, v in r.items() if k != "path"},
                           path=[{"from": e["from"], "to": e["to"], "trigger": e["trigger"],
                                  "by": e["by"]} for e in r["path"] or []])
                      for r in m["results"]],
        } for m in rep["machines"]],
    }


# ---------------------------------------------------------------- context

CONTEXT_FILES = [
    (".acumen.md", "/teach-acumen"), (".acumen/personas.md", "/persona"),
    (".acumen/features", "/features"), (".acumen/competitors.md", "/scout"),
    (".acumen/value.md", "/value"), (".acumen/value-chain.md", "/teach-acumen"),
    (".acumen/sources.md", "/teach-acumen"), ("DESIGN.md", "/brand"),
]


def last_changed(root: str, rel: str) -> float | None:
    import time
    full = os.path.join(root, rel)
    paths = []
    if os.path.isdir(full):
        for d, _, names in os.walk(full):
            paths += [os.path.join(d, n) for n in names if n.endswith(".md")]
    elif os.path.exists(full):
        paths = [full]
    if not paths:
        return None
    try:
        dirty = subprocess.run(["git", "status", "--porcelain", "--", rel], cwd=root,
                               capture_output=True, text=True).stdout.strip()
        date = subprocess.run(["git", "log", "-1", "--format=%ct", "--", rel], cwd=root,
                              capture_output=True, text=True).stdout.strip()
        if date and not dirty:
            return float(date)
    except OSError:
        pass
    return max(os.path.getmtime(p) for p in paths)


def run_context(root: str) -> dict:
    import datetime
    import time
    now = time.time()
    entries = []
    for rel, skill in CONTEXT_FILES:
        ts = last_changed(root, rel)
        e = {"file": rel, "skill": skill, "exists": ts is not None}
        if ts is not None:
            age = int((now - ts) // 86400)
            e.update(age_days=age, updated=datetime.date.fromtimestamp(ts).isoformat(),
                     state="fresh" if age < 30 else "aging" if age <= 90 else "stale")
            head_file = os.path.join(rel, "README.md") if os.path.isdir(os.path.join(root, rel)) else rel
            text = read_text(root, head_file) or ""
            hm = re.search(r"_Last updated:\s*(\d{4}-\d{2}-\d{2})", text)
            if hm:
                hd = datetime.date.fromisoformat(hm.group(1))
                e["header"] = hm.group(1)
                if abs((datetime.date.fromtimestamp(ts) - hd).days) > 7:
                    e["header_drift"] = True
        else:
            e["state"] = "missing"
        entries.append(e)
    rdir = os.path.join(root, ".acumen", "reports")
    reports = sorted(n for n in os.listdir(rdir) if n.endswith(".md")) if os.path.isdir(rdir) else []
    latest = max(reports, key=lambda n: os.path.getmtime(os.path.join(rdir, n))) if reports else None
    rep = run_check(root, write=False)
    counts = {r["file"]: r["count"] for r in rep["files"]}
    return {
        "root": root, "files": entries,
        "reports": {"count": len(reports), "latest": latest},
        "counts": {"personas": counts.get("personas.md"), "metrics": counts.get("value.md"),
                   "features": feature_summary(rep["features"], rep["machines"]) or None},
        "health": {"ok": rep["ok"],
                   "errors": len(rep["errors"]) + sum(len(r["errors"]) for r in rep["files"])
                   + sum(len(f["errors"]) + (1 if "drift" in f["flags"] else 0) for f in rep["features"] or [])
                   + sum(1 for m in rep["machines"] if rep["machine_failed"](m)),
                   "warnings": rep["warnings"] + [w for r in rep["files"] for w in r["warnings"]]},
        "missing": [{"file": e["file"], "skill": e["skill"]} for e in entries if not e["exists"]],
        "agents": agents_status(root),
    }


def print_context(ctx: dict) -> None:
    def rel_age(d):
        return "today" if d == 0 else "yesterday" if d == 1 else f"{d} days ago"
    extra = {".acumen/personas.md": ctx["counts"]["personas"] and f"{ctx['counts']['personas']} personas",
             ".acumen/value.md": ctx["counts"]["metrics"] and f"{ctx['counts']['metrics']} metrics",
             ".acumen/features": ctx["counts"]["features"]}
    for e in ctx["files"]:
        name = e["file"].replace(".acumen/", "") + ("/" if e["file"].endswith("features") else "")
        line = f"  {name} {'.' * max(2, 22 - len(name))} {e['state']:<8}"
        if e["exists"]:
            line += f" {rel_age(e['age_days']):<12}"
            if extra.get(e["file"]):
                line += f" {extra[e['file']]}"
            if e.get("header_drift"):
                line += f"  [header says {e['header']}]"
        print(line)
    r = ctx["reports"]
    print(f"  reports/ {'.' * 14} {r['count']} entries" + (f", latest {r['latest']}" if r["latest"] else ""))
    h = ctx["health"]
    print(f"\nhealth: {'OK' if h['ok'] else 'FAIL'}"
          + ("" if h["ok"] else f" · {h['errors']} findings (run `acumen.py check`)"))
    for w in h["warnings"]:
        print(f"warning: {w}")
    ag = ctx["agents"]
    if not any(v == "ok" for v in ag.values()):
        print("agents: no current Acumen block in CLAUDE.md/AGENTS.md (run `acumen.py agents --write`)")
    if ctx["missing"]:
        print("missing: " + ", ".join(f"{m['file']} ({m['skill']})" for m in ctx["missing"]))


# ---------------------------------------------------------------- lint

BUZZWORDS = ["seamless", "seamlessly", "leverage", "leverages", "robust", "cutting-edge",
             "game-changer", "game-changing", "best-in-class", "world-class", "revolutionize",
             "revolutionary", "synergy", "holistic", "empower", "empowers", "frictionless",
             "next-generation", "state-of-the-art", "intuitive", "delightful", "unlock value",
             "unlock the potential"]
PLACEHOLDER_WORDS = r"date|name|persona|metric|value|target|current|baseline|tbd|todo|description|insert|placeholder|\.\.\.|option [a-z]|what|who|why|how"
VERDICTS = ["Ship it", "Tighten it", "Rethink it"]
SIZE_RULES = {
    "small": {"parts": (1, 1), "banned": {"competitive-context", "wireframes", "engineering", "trade-offs",
                                           "existing-context", "orientation", "edge-cases"}},
    "medium": {"parts": (2, 3), "banned": {"competitive-context", "wireframes"}},
    "big": {"parts": (3, 5), "banned": set()},
}
INCREMENT_REQUIRED = ["The Bet", "Opportunity", "Target Audience", "Success Metric", "Proof", "Product Parts"]


def words(text: str) -> int:
    return len(re.findall(r"\w+", text))


def paragraphs(body: list) -> list[tuple[int, str]]:
    """Prose paragraphs (not bullets, tables, quotes, code, headings)."""
    out, cur, start = [], [], None
    for n, line, code in body + [(0, "", False)]:
        s = line.strip()
        prose = s and not code and not re.match(r"^([-*+]\s|\d+\.\s|\||>|#|<!--|```|\*\*[^*]+:\*\*)", s)
        if prose:
            if not cur:
                start = n
            cur.append(s)
        elif cur:
            out.append((start, " ".join(cur)))
            cur = []
    return out


def lint_text(text: str, path: str, root: str, kind: str | None) -> list[dict]:
    findings = []

    def add(line, sev, rule, msg):
        findings.append({"line": line, "severity": sev, "rule": rule, "message": msg})

    lines = strip_fences(text)
    # ---- mechanical slop tells, every artifact
    for n, line, code in lines:
        if code or line.strip().startswith("<!--"):
            continue
        for m in re.finditer(r"\[([^\]\n]{1,60})\](?!\()", line):
            if m.group(1).strip().lower() in ("", "x", " ") or not re.search(PLACEHOLDER_WORDS, m.group(1), re.I):
                continue
            add(n, "error", "placeholder", f"template placeholder left in: [{m.group(1)}]")
        if re.search(r"\b(TBD|TODO|XXX)\b", line):
            add(n, "error", "placeholder", "TBD/TODO left in")
        if re.search(r"\b(etc\.?|and more|and so on|among others)(?=\W|$)", line, re.I):
            add(n, "warn", "vague-scope", "open-ended scope ('etc.', 'and more'): name the items or cut them")
        if (re.search(r"\b(users|customers|people|teams)\s+(want|need|love|expect|prefer|hate)\b", line, re.I)
                and not re.search(r"\d|[\"“”]", line)):
            add(n, "warn", "unsupported-claim", "claim about users with no number or quote: who said it, how many?")
        low = line.lower()
        for b in BUZZWORDS:
            if re.search(r"(?<![\w-])" + re.escape(b) + r"(?![\w-])", low):
                add(n, "warn", "buzzword", f"'{b}' says nothing specific; describe the actual effect")
    # empty sections
    heads = [(n, len(line) - len(line.lstrip("#")), line) for n, line, code in lines
             if not code and re.match(r"^#{1,6} ", line)]
    content_lines = {n for n, line, code in lines if line.strip() and not re.match(r"^#{1,6} ", line)
                     and not line.strip().startswith("<!--") and line.strip() != "---"}
    for i, (n, lvl, line) in enumerate(heads):
        nxt = None
        for m, l2, _ in heads[i + 1:]:
            if l2 <= lvl:
                nxt = m
                break
        end = nxt if nxt else (lines[-1][0] + 1 if lines else n)
        has_child = any(n < m < end and l2 > lvl for m, l2, _ in heads)
        if not has_child and not any(n < x < end for x in content_lines):
            add(n, "error", "empty-section", f"empty section '{line.strip()}': fill it or delete it")

    if kind is None:
        if re.search(r"^\*\*Size:\*\*", text, re.M):
            kind = "increment"
        elif re.search(r"^#{2,3} Score Table", text, re.M):
            kind = "critique"
        elif "/.acumen/reports/" in os.path.abspath(path).replace("\\", "/") or text.startswith("---\nskill:"):
            kind = "report"
    lint_bets(text, root, add)
    if kind == "increment":
        lint_increment(text, root, add)
    elif kind == "critique":
        lint_critique(text, add)
    elif kind == "report":
        lint_report(text, path, add)
    return sorted(findings, key=lambda f: (f["line"], f["rule"])), kind


BET_KEYS = ["for", "outcome", "measure", "proof", "not building"]
BET_LINE = re.compile(r"^\s*[-*]\s+\*\*([A-Za-z ]+):\*\*\s*(.*)$")


def lint_bets(text: str, root: str, add) -> int:
    """Every bet block (bullets starting with **For:**) fills all five slots."""
    lines = strip_fences(text)
    blocks, cur = [], None
    for n, line, code in lines:
        m = None if code else BET_LINE.match(line)
        if m and m.group(1).strip().lower() == "for":
            cur = {"line": n, "slots": {}}
            blocks.append(cur)
        if cur is not None:
            if m:
                cur["slots"][m.group(1).strip().lower()] = (n, m.group(2).strip())
            else:
                cur = None
    if not blocks:
        return 0
    personas = persona_slugs(root)
    registry, _ = metric_registry(root)
    for b in blocks:
        for k in BET_KEYS:
            if k not in b["slots"]:
                add(b["line"], "error", "bet-slot", f"bet is missing '**{k.capitalize()}:**'")
        for k, (n, v) in b["slots"].items():
            if k not in BET_KEYS:
                continue
            if v.lower() in EMPTY:
                add(n, "error", "bet-slot", f"empty '{k}': write the value or 'unknown'")
                continue
            if v.lower().startswith("unknown"):
                add(n, "warn", "bet-unknown", f"'{k}' is unknown: find it before building")
                continue
            if k == "for" and personas is not None and not persona_match(untick(v), personas):
                add(n, "warn", "bet-persona", f"'{v}' is not in personas.md: flag it as new or use an existing persona")
            if k == "measure":
                if not re.search(r"\d[^→>]*(→|->|\bto\b)\s*\D{0,3}\d", v):
                    add(n, "error", "missing-baseline", "measure needs baseline → target with numbers (or 'unknown')")
                mid = re.search(r"`([^`]+)`", v)
                if mid and registry is not None and mid.group(1) not in registry:
                    add(n, "warn", "bet-metric", f"metric '{mid.group(1)}' is not in value.md's registry: add it via /value")
            if k == "proof" and "`" not in v and not re.match(r"^none\b\W+\w+(\W+\w+){2,}", v, re.I):
                add(n, "error", "no-proof", "proof must be an exact literal in backticks (test, event, route) or 'none' with a reason")
    return len(blocks)


def lint_increment(text: str, root: str, add) -> None:
    sm = re.search(r"^\*\*Size:\*\*\s*([A-Za-z]+)", text, re.M)
    size = sm.group(1).lower() if sm else None
    line_of = lambda pat: next((n for n, l, c in strip_fences(text) if re.search(pat, l)), 1)
    if size not in SIZE_RULES:
        add(line_of(r"^\*\*Size"), "error", "size", "Size must be Big, Medium, or Small")
        return
    secs = {slug(s["title"]): s for s in sections(text)}
    for req in INCREMENT_REQUIRED:
        if slug(req) not in secs:
            add(1, "error", "required-section", f"missing '## {req}'")
    for b in SIZE_RULES[size]["banned"]:
        if b in secs:
            add(secs[b]["line"], "error", "size-scope", f"'## {secs[b]['title']}' is skipped for {size.title()} increments")

    bet = secs.get("the-bet")
    if bet and not any(BET_LINE.match(l) and BET_LINE.match(l).group(1).strip().lower() == "for"
                       for n, l, c in bet["body"] if not c):
        add(bet["line"], "error", "bet-slot", "The Bet needs the bet block (For / Outcome / Measure / Proof / Not building)")
    if bet:
        prose = [p for p in paragraphs(bet["body"])]
        sentences = [x for p in prose for x in re.split(r"(?<=[.!?])\s+", p[1]) if x.strip()]
        if len(sentences) != 1:
            add(bet["line"], "error", "bet-one-sentence", f"The Bet must be exactly 1 sentence; found {len(sentences)}")
        tweet = " ".join(re.sub(r"^>\s*", "", l).strip(" *_") for n, l, c in bet["body"]
                         if l.strip().startswith(">") and "Customer Tweet" not in l).strip()
        if not tweet:
            add(bet["line"], "warn", "tweet", "no Customer Tweet")
        elif len(tweet) > 280:
            add(bet["line"], "error", "tweet", f"Customer Tweet is {len(tweet)} characters; the limit is 280")
    opp = secs.get("opportunity")
    if opp and len(paragraphs(opp["body"])) > 1:
        add(opp["line"], "error", "opportunity-one-paragraph", "Opportunity must be at most 1 paragraph")
    for key, s in secs.items():
        if key in ("the-bet", "opportunity"):
            continue
        for n, p in paragraphs(s["body"]):
            if words(p) > 60:
                add(n, "warn", "prose-block", f"{words(p)}-word prose block (cap ~3 lines / 60 words): use a table or bullets")

    metric = secs.get("success-metric")
    if metric:
        tables = [t for t in md_tables(metric["body"]) if "type" in [h.lower() for h in t["header"]]]
        if not tables:
            add(metric["line"], "error", "success-metric", "Success Metric needs a table with a Type column")
        else:
            t = tables[0]
            h = [x.lower() for x in t["header"]]
            ti, bi = h.index("type"), (h.index("baseline") if "baseline" in h else None)
            types = [r["cells"][ti].strip("* ").lower() if ti < len(r["cells"]) else "" for r in t["rows"]]
            if types.count("success") != 1:
                add(t["line"], "error", "one-success-metric", f"exactly 1 Success metric required; found {types.count('success')}")
            if types.count("counter") > 1:
                add(t["line"], "error", "one-guardrail", "at most 1 Counter (guardrail) metric")
            if bi is not None:
                for r in t["rows"]:
                    b = r["cells"][bi].strip() if bi < len(r["cells"]) else ""
                    if b.lower() in EMPTY or b in ("?",) or re.match(r"^\[.*\]$", b):
                        add(r["line"], "error", "missing-baseline", "no baseline: a target without a current number is a wish")
                    elif b.lower() == "unmeasured":
                        add(r["line"], "warn", "missing-baseline", "baseline unmeasured: say how it will be measured")

    proof = secs.get("proof")
    if proof:
        tables = [t for t in md_tables(proof["body"]) if t["header"] and t["header"][0].lower() == "proof"]
        if not tables:
            add(proof["line"], "error", "proof", "Proof needs the table: Proof | Declaration | Lands in")
        else:
            registry, _ = metric_registry(root)
            kinds = {}
            for r in tables[0]["rows"]:
                k = r["cells"][0].split(":")[0].strip("* ").lower()
                kinds[k] = r
            for k in ("functional", "usage", "value", "entry points"):
                r = kinds.get(k)
                if r is None:
                    add(tables[0]["line"], "error", "proof", f"Proof is missing the '{k.title()}' row")
                    continue
                d = r["cells"][1] if len(r["cells"]) > 1 else ""
                if "`" in d:
                    if k == "value" and registry is not None and untick(d) not in registry:
                        add(r["line"], "warn", "proof", f"metric '{untick(d)}' is not in value.md's registry (add it via /value)")
                    continue
                if k in ("functional", "usage") and re.match(r"^none\b\W+\w+(\W+\w+){2,}", d.strip(), re.I):
                    continue
                add(r["line"], "error", "proof",
                    f"{k.title()} proof must be an exact literal in backticks" +
                    (" or 'none' with a reason" if k in ("functional", "usage") else ""))
            if all(kinds.get(k) and "`" not in kinds[k]["cells"][1] for k in ("functional", "usage") if kinds.get(k)):
                if kinds.get("functional") and kinds.get("usage"):
                    add(tables[0]["line"], "error", "no-proof", "no functional proof and no usage event: nothing would show it works")

    parts = secs.get("product-parts")
    if parts:
        n_parts = sum(1 for n, l, c in parts["body"] if not c and l.startswith("### "))
        lo, hi = SIZE_RULES[size]["parts"]
        if not lo <= n_parts <= hi:
            add(parts["line"], "error", "product-parts",
                f"{size.title()} increments have {lo if lo == hi else f'{lo}-{hi}'} product part(s); found {n_parts}")
    if "trade-offs" in secs:
        m = re.search(r"\*\*Deliberately not building:\*\*\s*(\S.*)", text)
        if not m:
            add(secs["trade-offs"]["line"], "error", "free-lunch",
                "missing '**Deliberately not building:**': if nothing is cut, the scope isn't real")


def lint_critique(text: str, add) -> None:
    lines = strip_fences(text)
    score = None
    for t in md_tables(lines):
        h = [x.lower() for x in t["header"]]
        if h[:1] == ["dimension"] and any("score" in x for x in h):
            score = t
            break
    if score is None:
        add(1, "error", "score-table", "missing Score Table (Dimension | Score | Key Finding)")
    else:
        si = next(i for i, x in enumerate(score["header"]) if "score" in x.lower())
        total, values, total_row = None, [], None
        for r in score["rows"]:
            name = r["cells"][0].strip("* ").lower()
            cell = r["cells"][si] if si < len(r["cells"]) else ""
            if name == "total":
                m = re.search(r"(\d+)\s*/\s*40", cell)
                total, total_row = (int(m.group(1)) if m else None), r
                continue
            m = re.match(r"^\**\s*(\d)\s*\**$", cell.strip())
            if not m or not 0 <= int(m.group(1)) <= 4:
                add(r["line"], "error", "score-range", f"score for '{r['cells'][0]}' must be 0-4; found '{cell}'")
            else:
                values.append(int(m.group(1)))
        if len(score["rows"]) - (1 if total_row else 0) != 10:
            add(score["line"], "error", "score-dimensions", "the Score Table has exactly 10 dimensions")
        if total_row is None or total is None:
            add(score["line"], "error", "score-total", "missing Total row (N/40)")
        elif total != sum(values):
            add(total_row["line"], "error", "score-total", f"Total says {total}/40; the scores add up to {sum(values)}/40")
    verdict = section(text, "Verdict", 3)
    if verdict is None:
        add(1, "error", "verdict", "missing '### Verdict'")
    else:
        body = " ".join(l for _, l, _ in verdict["body"])
        found = [v for v in VERDICTS if v.lower() in body.lower()]
        if len(found) != 1:
            add(verdict["line"], "error", "verdict", f"Verdict must be exactly one of {', '.join(VERDICTS)}")
    cut = section(text, "Cut List", 3)
    if cut:
        tables = md_tables(cut["body"])
        if not tables or len(tables[0]["rows"]) != 3:
            add(cut["line"], "error", "cut-list", "Cut List has exactly 3 rows")
    risky = section(text, "Riskiest Assumptions", 3)
    if risky:
        n = sum(1 for _, l, _ in risky["body"] if re.search(r"\*\*Assumption\*\*", l))
        if n > 3:
            add(risky["line"], "error", "assumptions", f"at most 3 riskiest assumptions; found {n}")


def lint_report(text: str, path: str, add) -> None:
    m = re.match(r"^---\n(.*?)\n---\n", text, re.S)
    if not m:
        add(1, "error", "report-frontmatter", "reports start with frontmatter: skill, topic, date")
        return
    meta = dict(re.findall(r"^([a-z]+):\s*(.+)$", m.group(1), re.M))
    for k in ("skill", "topic", "date"):
        if k not in meta:
            add(1, "error", "report-frontmatter", f"frontmatter is missing '{k}'")
    if all(k in meta for k in ("skill", "topic", "date")):
        want = f"{meta['skill']}-{slug(meta['topic'])}-{meta['date']}.md"
        if os.path.basename(path) != want:
            add(1, "error", "report-name", f"file should be named {want}")
        if not re.match(r"^\d{4}-\d{2}-\d{2}$", meta["date"]):
            add(1, "error", "report-frontmatter", "date must be YYYY-MM-DD")


# ---------------------------------------------------------------- agents

AGENTS_START = "<!-- acumen:agents:start -->"
AGENTS_END = "<!-- acumen:agents:end -->"
AGENTS_FILES = ["CLAUDE.md", "AGENTS.md"]


def agents_block(root: str) -> str:
    here = os.path.abspath(__file__)
    rel = os.path.relpath(here, root)
    script = rel if not rel.startswith("..") else here.replace(os.path.expanduser("~"), "~", 1)
    return (f"{AGENTS_START}\n"
            "## Product (Acumen)\n\n"
            "- Before a user-facing change, state the bet: who it is for, the outcome, the measure "
            "(baseline → target), the proof, what you are not building. Unknown slot: write `unknown`, never invent it.\n"
            "- Use the personas, metrics and features in `.acumen/`. Anything new is flagged as new.\n"
            "- Build the smallest change that moves the measure.\n"
            f"- After shipping, update `.acumen/features/` and run `python3 {script} check`.\n"
            f"{AGENTS_END}")


def agents_status(root: str) -> dict:
    want = agents_block(root)
    out = {}
    for name in AGENTS_FILES:
        text = read_text(root, name)
        if text is None:
            out[name] = "absent"
        elif AGENTS_START not in text:
            out[name] = "missing"
        else:
            cur = text[text.index(AGENTS_START):text.index(AGENTS_END) + len(AGENTS_END)] if AGENTS_END in text else ""
            out[name] = "ok" if cur == want else "stale"
    return out


def sync_agents(root: str, write: bool) -> dict:
    """Keep the Acumen block in CLAUDE.md / AGENTS.md. Creates CLAUDE.md if neither exists."""
    status = agents_status(root)
    if not write:
        return status
    want = agents_block(root)
    targets = [n for n in AGENTS_FILES if status[n] != "absent"] or ["CLAUDE.md"]
    for name in targets:
        path = os.path.join(root, name)
        text = read_text(root, name) or ""
        if AGENTS_START in text and AGENTS_END in text:
            a, b = text.index(AGENTS_START), text.index(AGENTS_END) + len(AGENTS_END)
            text = text[:a] + want + text[b:]
        else:
            text = (text.rstrip() + "\n\n" if text.strip() else "") + want + "\n"
        with open(path, "w", encoding="utf-8") as f:
            f.write(text)
    return agents_status(root)


# ---------------------------------------------------------------- main

def main() -> int:
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--root", default=".")
    common.add_argument("--json", action="store_true")
    ap = argparse.ArgumentParser(prog="acumen.py", description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("context", parents=[common], help="what context exists and its health")
    c = sub.add_parser("check", parents=[common], help="validate .acumen/ files and cross-references")
    c.add_argument("--write", action="store_true", help="regenerate indexes and charts")
    g = sub.add_parser("agents", parents=[common], help="keep the Acumen block in CLAUDE.md / AGENTS.md")
    g.add_argument("--write", action="store_true", help="add or refresh the block")
    l = sub.add_parser("lint", parents=[common], help="lint an artifact")
    l.add_argument("file")
    l.add_argument("--type", choices=["increment", "critique", "report", "generic"])
    args = ap.parse_args()
    root = os.path.abspath(args.root)

    if args.cmd in ("context", "check"):
        if not os.path.isdir(os.path.join(root, ".acumen")) and not os.path.exists(os.path.join(root, ".acumen.md")):
            msg = "no Acumen context here; run /teach-acumen"
            print(json.dumps({"error": msg}) if args.json else msg)
            return 2
    if args.cmd == "agents":
        st = sync_agents(root, args.write)
        if args.json:
            print(json.dumps(st, indent=2))
        else:
            for k, v in st.items():
                print(f"  {k} {'.' * (12 - len(k))} {v}")
        return 0 if any(v == "ok" for v in st.values()) else 1
    if args.cmd == "context":
        ctx = run_context(root)
        print(json.dumps(ctx, indent=2) if args.json else "", end="")
        if not args.json:
            print_context(ctx)
        return 0
    if args.cmd == "check":
        rep = run_check(root, args.write)
        if args.json:
            print(json.dumps(check_json(rep), indent=2))
        else:
            print_check(rep)
        return 0 if rep["ok"] else 1
    try:
        with open(args.file, encoding="utf-8") as f:
            text = f.read()
    except OSError as e:
        print(f"cannot read {args.file}: {e}")
        return 2
    kind = None if args.type in (None,) else (None if args.type == "generic" else args.type)
    findings, kind = lint_text(text, args.file, root, kind if args.type != "generic" else "generic")
    errors = [f for f in findings if f["severity"] == "error"]
    tells = sorted({f["rule"] for f in findings if f["rule"] in
                    ("placeholder", "vague-scope", "unsupported-claim", "buzzword", "missing-baseline",
                     "free-lunch", "no-proof", "empty-section")})
    if args.json:
        print(json.dumps({"file": args.file, "type": kind or "generic", "ok": not errors,
                          "mechanical_tells": tells, "findings": findings}, indent=2))
    else:
        for f in findings:
            print(f"{args.file}:{f['line']}: {f['severity']} {f['rule']}: {f['message']}")
        print(f"\n{kind or 'generic'} · {len(errors)} errors · {len(findings) - len(errors)} warnings · "
              f"{len(tells)} mechanical slop tells{': ' + ', '.join(tells) if tells else ''} · "
              f"{'FAIL' if errors else 'OK'}")
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
