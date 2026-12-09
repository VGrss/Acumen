# State machines

Read this when `/features` is asked about a lifecycle, a status field, or a "can X ever happen to Y?" question.

Mindset: Most product bugs and most stuck users live in a lifecycle nobody drew. "Can a canceled customer be charged?" "What happens if the card fails during the trial?" "Who gets a past-due account moving again?" These are state machine questions, and you answer them by drawing the graph and checking it, not by reading code and hoping. Describe states in the user's words and transitions as what the user sees happen. Rules are what must never (or always) be possible. A script checks the graph and draws the chart, so the picture can't drift from the table.

## Files

```
.acumen/features/states/
  subscription.md    # one file per lifecycle; file name = machine ID
  order.md
```

The machines are listed in the feature map's generated README index, and each feature row shows which machines it appears in.

### Machine file contract

An H1, one paragraph in the user's terms, meta bullets, then **exactly these four H2s in this order**:

```markdown
# Subscription

What a customer's subscription goes through, from free trial to cancellation.

- owner: @dana
- source: `src/billing/subscription.ts`

## States
- `trial` — Trying it free [start]
- `active` — Paying
- `past_due` — Card failed, still has access
- `canceled` — No access [end]

## Transitions
| From | To | Trigger | By | Feature | Anchor |
|------|----|---------|----|---------|--------|
| trial | active | adds a card | user | billing-settings | `subscription_activated` |
| trial | canceled | the trial ends without a card | time | — | none |
| active | past_due | the renewal charge fails | system | — | `invoice.payment_failed` |
| past_due | active | updates the card | user | billing-settings | `card_updated` |
| * | canceled | cancels | user | billing-settings | `subscription_canceled` |

## Rules
- never: `canceled -> active` — a canceled subscription is never billed again
- reach: `past_due -> active` — a past-due customer can always get back

## Chart
```

| Part | Contract | Checked |
|------|----------|---------|
| `owner` | name, or `unowned` | required |
| `source` | optional: the file where the state is stored | must exist |
| State | `` `id` — label `` + tags. `id` is the literal value from code; label is what the user sees | id must appear as a quoted string in code, unless tagged `[derived]` (computed, not stored) |
| Tags | `[start]` (at least one), `[end]` (at least one, no exits), `[derived]` | graph checks |
| From / To | state ids; `*` in From means "every non-end state" | must be declared states |
| Trigger | what the user sees happen ("the renewal charge fails"), never a function name | required |
| By | `user`, `admin`, `system`, `time` | enum |
| Feature | feature ID from `.acumen/features/`, or `—` | must have a feature file |
| Anchor | the literal event, webhook, or handler in code, or `none` | must appear in code |
| `never: a -> b` | `b` must not be reachable from `a` by **any** path | the checker gives the shortest counterexample path |
| `reach: a -> b` | `b` must be reachable from `a` | |

### What the checker finds

| Finding | Means |
|---------|-------|
| rule broken | a `never` path exists (with the exact path), or a `reach` target is cut off |
| `unreachable` | a state no start state leads to: dead code or a missing transition |
| `dead-end` | a non-end state with no way out: users get stuck here forever |
| `trap` | a state that can move but can never reach an end, e.g. an endless retry loop |
| `end-with-exit` | an `[end]` state with transitions out, so it isn't really an end |
| waiting | states only `system`/`time` can move on. Not an error, but this is where users wait, and where support tickets come from |
| `drift` | a state id, anchor, source, or feature ID the repo doesn't have |
| `unanchored` | transitions with `Anchor: none`, which nobody can observe in analytics or logs |

## The checker

The `/features` checker (`scripts/check_features.py`) checks state machines in the same run as features. `--write` regenerates every chart, and `--json` includes counterexample paths under `state_machines`.

## Behavior

### With an argument: map one lifecycle

1. **Find it in code.** Status enums and columns, DB check constraints, state machine libraries (XState, AASM, django-fsm, statesman), reducers, webhook handlers, cron jobs, and every place that writes the status field. Each write site is a transition.
2. **Write the table from code, literally.** State ids are the exact values; anchors are the exact event or handler names. Then translate labels and triggers into the user's words.
3. **Ask the user for the rules.** This is the one thing code can't tell you: "What must never happen to a [entity]?" and "What must always stay possible?". Write at least one rule. A machine without rules gets drawn but proves nothing (`no-rules` flag).
4. **Run the `/features` checker with `--write`.** Show the chart as a `mermaid` block.
5. **Hand off**, in this order:
   - **Broken rules**: one line each, with the rule, why it matters, and the counterexample path from the report. If the machine describes code, replay that path against the real code (test or live repro). If it doesn't reproduce, the table is wrong until proven otherwise; fix the table, never the rule.
   - **Dead ends, traps, unreachable states**: each is either a table error (fix it) or a real product gap (report it; suggest `/diagnose` or `/workshop`).
   - **Waiting states**: where users depend on the system or support. Name them; they're candidates for a user-facing escape hatch.
   - **What the machine leaves out**: states or transitions you merged or skipped.

Keep a chart readable: aim for ≤ 12 states and ≤ 20 transitions. Merge states the user can't tell apart. Use `[derived]` for display-only states. Split a lifecycle into two machines before you let one sprawl.

### Maintenance

Machines are covered by the `/features` maintenance pass: one source-wave subagent per machine file, the same doc-drift vs product-regression split, and a discovery sweep for status-like fields with no machine file. A rule that now breaks is a **product regression**: report it with the path; never delete or weaken the rule.

## Connections

- Feature files: the Feature column ties each transition to the feature where the user triggers it. Lifecycle gotchas belong in that feature's `Gotchas`.
- `/increment`: a scope that changes a lifecycle includes the before/after transitions and any new rule, and updates the machine file.
- `/diagnose`: traps, dead ends, and waiting states are where users get stuck. Query each transition's anchor in analytics to see how many entities sit in each state.

## NEVER

- Edit the generated chart or index blocks by hand
- Name states or triggers in code terms in labels: "past_due" is the id, "Card failed, still has access" is the label
- Invent a state id, event, or handler that isn't in the code; write `none` and mark it unanchored
- Weaken or delete a rule to make the checker pass; a broken rule is the most valuable thing this skill finds
- Hide a transition to make the chart prettier without listing it under "what the machine leaves out"
- Map a lifecycle with more than one "real" status field as one machine; split it, or use parallel machines
