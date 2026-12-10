# Saved searches

**Size:** Small
**Date:** 2026-12-09
**Status:** Draft

## The Bet
Saved searches let a weekly reporter rerun last week's lookups in one click and send the report before 10:00.

- **For:** Weekly Reporter
- **Outcome:** reruns last week's searches in one click and sends the report before 10:00
- **Measure:** `search-success-rate` 62% → 75%
- **Proof:** `saved_search_run`
- **Not building:** saved searches shared across a team

> **Customer Tweet**
> *Monday report done in 8 minutes. My saved searches pull last week's numbers before my coffee cools.*

## Opportunity
Every Monday the reporter retypes the same 4 searches (12 of 15 interviewees said so) to rebuild figures from last week.

- **Observed**: 12 of 15 interviewees retype the same queries weekly.
- **Unknown**: whether saved searches reduce time to send.

## Target Audience

| Persona | Behavior that makes them the fit | Current workaround | Why they'd switch |
|---------|----------------------------------|--------------------|-------------------|
| Weekly Reporter | runs the same searches every Monday | a sticky note of queries | one click instead of four |

## Success Metric

| Metric | Type | Baseline | Target | Revenue connection |
|--------|------|----------|--------|--------------------|
| `search-success-rate` | Success | 62% | 75% | retention of paying reporters |
| support tickets about search | Counter | 3/week | 5/week | support cost |

## Proof

| Proof | Declaration | Lands in |
|-------|-------------|----------|
| Functional: does it run? | `e2e/saved-search.spec.ts` | `test:` |
| Usage: is it used? | `saved_search_run` | `event:` |
| Value: does it matter? | `search-success-rate` | `metric:` |
| Entry points | route `/search/saved`, nav `Saved` | `route:` / `nav:` |

## Product Parts

### Saved search list

**What it does:** shows the reporter's saved searches above recent notes.
**Default behavior:** the 5 most recent saved searches, newest first.
