---
name: features
description: Build and maintain the feature map — what features exist, how users reach them, what proves they work — and the state machines behind them (subscriptions, orders, onboarding) with rules that must always hold. One file each, checked by a script. Use after shipping, when planning, before changing a lifecycle, or to answer "can X ever happen to Y?".
user-invocable: true
argument-hint: "[feature, area, or '<entity> states']"
---

## MANDATORY PREPARATION

Invoke /product-thinking — it contains product principles and the **Context Gathering Protocol**. Follow the protocol before proceeding — if no product context exists yet, you MUST run /teach-acumen first.

---

Mindset: Know what you've built before deciding what to build next. A feature map is only worth what it can prove. Every claim in it points at something a script can find: a persona heading, a route, a file, an event name. What the script can't find is drift; what nobody declared is unproven. Status is computed, never asserted.

## The map

```
.acumen/features/
  README.md          # index (generated block) + Areas, Gaps, Decay watch
  search-notes.md    # one file per user-facing feature; file name = feature ID
  billing.md
  states/
    subscription.md  # one file per lifecycle (state machine)
```

**State machines** (`states/`) map how an entity moves between features: its states, an exact transitions table, and `never:` / `reach:` rules. The same checker verifies them (reachability, dead ends, traps, rules with the shortest counterexample path) and generates each Mermaid chart. **When the request involves a lifecycle, a status field, or a "can X ever happen?" question, read `reference/states.md`** and follow it.

### Feature file contract

An H1, one paragraph in the user's terms, two meta bullets, then **exactly these four H2s in this order**. Every bullet in the first three sections is `key: value`, with the literal in backticks.

```markdown
# Search notes

Lets a weekly reporter find a past note by title or body text and open it.

- lifecycle: shipping
- owner: @dana

## Serves
- persona: `weekly-reporter`

## How users reach it
- route: `/search` — toolbar "Search" button
- nav: `Search`
- command: `notes search <query>`

## What proves it works
- test: `e2e/search.spec.ts`
- event: `search_performed`
- metric: `Search success rate`

## Gotchas
- Results are debounced; a fixed sleep gives flaky proof.
```

| Key | Section | Must resolve to |
|-----|---------|-----------------|
| `lifecycle` | meta | one of `planned`, `shipping`, `beta`, `flagged`, `deprecated` |
| `owner` | meta | a name, or `unowned` |
| `persona` | Serves | an H2 in `.acumen/personas.md` (slug match) |
| `route`, `api` | How users reach it | the static part appears in source, or as a path in the file tree (`/settings/billing` ↔ `app/settings/billing/page.tsx`) |
| `nav` | How users reach it | the exact UI label appears in source |
| `command` | How users reach it | every subcommand token (after the binary, skipping `<args>` and `--flags`) appears as a quoted string in source |
| `file` | How users reach it | a path that exists (use for entry points the other keys can't express) |
| `other` | How users reach it | not checked — last resort, counts as unanchored |
| `test`, `verify` | What proves it works | an existing file: an automated test, or a verification recipe (e.g. `.claude/skills/verify-<app>/features/<id>.md`) |
| `event` | What proves it works | the exact analytics event name, as a quoted string in source |
| `metric` | What proves it works | a metric named in `.acumen/value.md` |

`test` or `verify`, `event`, and `metric` are **mandatory declarations**. Write `none` when it doesn't exist. Absence must be explicit: an undeclared proof is a layout error, a declared `none` is an honest "unproven".

**Functional proof** (`test`/`verify`) answers "does it run?". **Usage proof** (`event`) answers "is it used?". **Value proof** (`metric`) answers "does it matter?". Link to a verification skill; don't copy one. If the repo has a `verify-<app>` skill, `verify:` points at its feature file and engineering owns the driving recipe.

### Computed status

The checker derives these. Never write them by hand.

| Status | Means |
|--------|-------|
| `proven` | functional proof file exists **and** event found in code |
| `tested` | functional proof only |
| `instrumented` | event only |
| `unproven` | neither |
| `planned` | `lifecycle: planned`: scoped by `/increment`, not built yet. Persona and metric are checked; code anchors resolve once it ships |

Flags: `drift` (a declared anchor wasn't found), `orphan` (no persona resolves), `unanchored` (no entry point resolves), `unvalued` (no metric in value.md), `unowned`.

## The checker

Ships with this skill at `scripts/check_features.py` (Python 3 stdlib, no install). Run from the project root:

```bash
python3 <this skill's directory>/scripts/check_features.py            # check: exit 1 on layout errors, drift, or stale index
python3 <this skill's directory>/scripts/check_features.py --write    # also regenerate the README index block
python3 <this skill's directory>/scripts/check_features.py --json     # machine-readable report
```

Other skills locate it with:

```bash
CHECK=$(ls .claude/skills/features/scripts/check_features.py .agents/skills/features/scripts/check_features.py ~/.claude/skills/features/scripts/check_features.py ~/.agents/skills/features/scripts/check_features.py 2>/dev/null | head -1)
```

The README block between `<!-- acumen:feature-index:start -->` and `<!-- acumen:feature-index:end -->` is the checker's output. Edit the feature files, then `--write`. Areas, Gaps and Decay watch below the block are yours.

## Behavior

### Migration (legacy `.acumen/features.md`)

If `.acumen/features.md` exists and `.acumen/features/` doesn't: create one file per table row, carry persona/owner/status over, set every proof to `none` unless you find it in the code (then resolve it properly), move Areas/Gaps/Decay Watch into the README, run `--write` until layout errors are zero, then delete `features.md` and tell the user. Drift is fine at this point: report it, don't hide it.

### With `<entity> states`: map one state machine

Follow `reference/states.md`.

### With an argument: add or update one feature

1. Find the feature in code: its routes, UI labels, commands, tests, analytics calls.
2. Write or update its file to the contract. Use the literal strings from code, copied exactly, never paraphrased.
3. Ask the user only for what code can't tell you: owner, lifecycle, which persona.
4. Run the checker with `--write`. Fix every layout error and every drift you caused. Report the computed status.

### Without an argument: maintenance pass

The unit of rigor is the feature. End in exactly one outcome and say which:

- **clean**: every feature file checked, nothing to change.
- **changed**: map corrections made, and the checker passes (or the remaining drift is a product regression, reported).
- **blocked**: coverage couldn't finish; say exactly what blocked it.

Steps:

1. **Run the checker.** Its report is the baseline. Fix layout errors first.
2. **Source wave.** One read-only subagent per feature file and per state machine file, run concurrently. Each one reads the source behind that feature and returns: what the feature does today, its literal entry points / test files / event names, and any drift against the file, with file citations. Subagents never edit.
3. **Reconcile.** Apply the corrections. A `planned` feature whose code has now shipped gets its lifecycle flipped, and its declared proofs must then resolve. If the increment promised a test or event that didn't ship, that's a regression, not doc drift. Drift has exactly two resolutions:
   - **doc drift**: the app changed and the map is wrong → fix the map.
   - **product regression**: the map is right and the app is broken (event removed, test deleted, route gone by mistake) → report it to the user; never weaken the map to make the check pass.
4. **Coverage sweep.** Look for user-facing surfaces missing from the map: routes, pages, commands, nav entries, feature flags. Also look for status-like fields (enums, `status` columns, state machine libraries) with no file in `states/`. Cite a concrete source path before calling one missing, then add a file.
5. **Re-run with `--write`** and confirm exit 0 (or that remaining drift is reported regressions).
6. **Update README prose:** Areas (purpose + features per area), Gaps (from personas and strategy), Decay watch (driven by the flags: `unowned`, `unproven`, `orphan` features each need a conscious invest / maintain / kill call).

## NEVER

- Write a status, flag, index row, or chart by hand; only the checker produces them
- Weaken or delete a state machine rule to make the checker pass; a broken rule is the most valuable finding
- Paraphrase an anchor: `search_performed` is not "search event", `/settings/billing` is not "billing page"
- Weaken a proof (swap a test for `none`, drop an entry point) to make the checker pass
- Mark a feature `proven` through one entry point when the file lists others the proof never touches
- List implementation details as features: "uses Redis caching" is not a feature
- Invent metrics or events that aren't actually tracked; write `none`
- Pad the map with trivial entries; if it's not a meaningful user capability, leave it out
