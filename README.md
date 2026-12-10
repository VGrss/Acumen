# Acumen

Product fluency for AI. 1 skill, 19 commands, and a script that checks the work: sharp product thinking, verified instead of hoped for.

## Why Acumen?

[Impeccable](https://github.com/pbakaus/impeccable) taught AI to generate sophisticated frontend design. Acumen does the same for product management.

Every LLM learned from the same generic templates. Without guidance, you get the same predictable product slop: vague value props, demographic personas, vanity metrics, feature checklists with no thesis, and specs that could belong to any company.

Acumen fights that bias with:
- **One unit of product work, the bet**: for whom, the outcome, the measure (baseline → target), the proof, what's not built. Empty slots say `unknown` instead of being invented, and `acumen.py lint` checks every bet
- **Product drive in every session**: `/teach-acumen` adds a short block to your CLAUDE.md / AGENTS.md so your agent states the bet before any user-facing change, not only when a skill runs
- **A core skill** with 7 domain-specific reference documents ([view source](source/skills/product-thinking/))
- **19 commands** organized in 6 layers, from context gathering to shipping changelogs
- **24 named slop tells**: 8 caught mechanically by `acumen.py lint`, 16 left to judgment
- **One deterministic script** (`acumen.py`, Python 3 stdlib) that checks context files, cross-references, feature proofs, state machine rules, and artifact templates, so mechanical rules are enforced, not remembered

![acumen.py check finding drift, a miscomputed confidence level, and a broken state machine rule with its counterexample path](images/acumen-check.svg)

*Real output on the test fixture after three edits: a renamed analytics event, a hand-typed confidence level, and a support action that reactivates canceled subscriptions.*

## What's Included

### The Skill: product-thinking

A comprehensive product skill with 7 deep-dive references ([view skill](source/skills/product-thinking/SKILL.md)):

| Reference | Covers |
|-----------|--------|
| [Problem Discovery](source/skills/product-thinking/reference/problem-discovery.md) | JTBD, Five Whys, Switch Framework, interview anti-patterns |
| [User Segmentation](source/skills/product-thinking/reference/user-segmentation.md) | Behavioral cohorts, personas, anti-personas, journey mapping |
| [Prioritization & Strategy](source/skills/product-thinking/reference/prioritization-strategy.md) | ICE/RICE limitations, sequencing logic, regret minimization |
| [Metrics & Measurement](source/skills/product-thinking/reference/metrics-measurement.md) | Metric trees, counter-metrics, leading indicators, north stars |
| [Specification Craft](source/skills/product-thinking/reference/specification-craft.md) | Working backward, acceptance criteria, edge case categories |
| [Stakeholder Alignment](source/skills/product-thinking/reference/stakeholder-alignment.md) | DACI, disagree-and-commit, managing upward, pre-mortems |
| [Competitive Intelligence](source/skills/product-thinking/reference/competitive-intelligence.md) | Moat analysis, win/loss, competitive response playbooks |

### 19 Commands in 6 Layers

#### Context Layer (build & maintain product knowledge)

| Command | What it does |
|---------|--------------|
| `/teach-acumen` | One-time setup that gathers product context and saves it to `.acumen.md` |
| `/scout` | Build and maintain a living competitor map. Supports quick scans and deep analysis |
| `/persona` | Build and maintain behavioral personas grounded in real user patterns |
| `/features` | Build and maintain the feature map: what exists, how users reach it, what proves it works, plus the state machines behind them (subscriptions, orders, onboarding) with never/reach rules. One file each, checked by a script that also draws the charts |
| `/value` | Map per-persona value delivery to the usage and north star metrics that prove it |
| `/brand` | Build and maintain `DESIGN.md` — a structured visual identity contract for coding agents |

#### Audit Layer (assess product health)

| Command | What it does |
|---------|--------------|
| `/orientation` | Audit product identity — what we do, for whom, whether the feature surface is coherent with the thesis |
| `/defensibility` | Audit what's hard to copy — moats, switching costs, data advantages, network effects, and AI-era resilience |
| `/diagnose` | Find what's broken and what's underexploited — problems **and** opportunities — grounded in data, value delivery, and features. Hands findings to `/workshop` |

#### Ideate Layer (diverge on solutions)

| Command | What it does |
|---------|--------------|
| `/workshop` | Diverge on one problem or opportunity — generate many genuinely different solution shapes before committing. Hands the chosen shape to `/increment` |

#### Craft Layer (build product artifacts)

| Command | What it does |
|---------|--------------|
| `/roadmap` | Plan a sequence of bets, break into shippable increments, prioritize |
| `/increment` | Scope a single product increment end-to-end — context, spec, implementation, wireframes, and engineering. Typically the option chosen out of `/workshop`. Leads to `/critique-product` |
| `/critique-product` | Evaluate and validate a PM artifact — score for rigor, test riskiest assumptions, and decide if it's ready to ship |

#### Communicate Layer (share with the world)

| Command | What it does |
|---------|--------------|
| `/narrate` | Write product communication for a specific audience, including when stakes are high and stakeholders disagree |
| `/changelog` | Write a changelog from recent PRs and commits, grounded in feature context |

#### Meta Layer (manage Acumen itself)

| Command | What it does |
|---------|--------------|
| `/catchup` | Pull latest code from main and summarize recent changes in product-friendly terms. Also prints a `.acumen/` health snapshot (which files exist, freshness, what's missing) |
| `/update-acumen` | Fetch the latest Acumen skills from GitHub and update local copies |
| `/cheatsheet` | Print a quick-reference cheatsheet of all Acumen skills, organized by layer |
| `/feedback` | Walk through structured feedback and submit it as a GitHub Issue on the Acumen repo |

#### Usage Examples

**`/diagnose`** - Find the real problem
```
/diagnose why churn spiked in Q1
/diagnose onboarding drop-off
```

**`/orientation`** - Audit product identity
```
/orientation
/orientation after the pivot
```

**`/workshop`** - Ideate on opportunities
```
/workshop integration onboarding
/workshop expanding into enterprise
```

**`/increment`** - Scope a shippable increment
```
/increment self-serve team onboarding
/increment real-time collaboration on dashboards
```

**`/changelog`** - Write a changelog
```
/changelog last 7 days
/changelog since v2.1
```

**`/critique-product`** - Score and validate an artifact
```
/critique-product the PRD I just wrote
/critique-product our Q3 roadmap
```

**`/catchup`** - Catch up with the codebase
```
/catchup
/catchup since Monday
/catchup last 2 weeks
```

### Anti-Patterns: AI Product Slop

24 named tells ([full table](source/skills/product-thinking/SKILL.md#the-slop-test)). Eight are mechanical, so `acumen.py lint` catches them and they must be fixed. The rest need judgment.

| Caught by `acumen.py lint` | Left to judgment |
|---|---|
| Placeholder left in (`[date]`, `TBD`) | Template filler · Demographic persona |
| Unsupported claim ("users want…" with no number or quote) | Inverted solution · Vanity metric |
| Vague scope ("etc.", "and more") | Phantom feature · Greenfield spec |
| Missing baseline (target without a current number) | Strategy of everything · Feature roadmap |
| Free lunch (no "Deliberately not building") | Generic risk · Consensus document |
| Unprovable (no test and no event) | Kitchen-sink screen · Net-new surface |
| Buzzword ("seamless", "leverage") | Config escape hatch · Feature checklist |
| Empty section | Tautology story · Blind spots |

## Architecture

```
source/                          # Source of truth
  skills/
    product-thinking/            # Core skill (not user-invocable)
      SKILL.md
      reference/                 # 7 domain-specific reference docs
      scripts/acumen.py          # context · check · lint (Python 3 stdlib)
    teach-acumen/SKILL.md        # Context: setup
    scout/SKILL.md               # Context: competitors (+ deep analysis)
    profile/SKILL.md             # Context: personas
    features/                    # Context: feature map
      SKILL.md
      reference/states.md        # State machine contract
    value/SKILL.md               # Context: per-persona value & metrics
    brand/SKILL.md               # Context: DESIGN.md visual identity
    catchup/SKILL.md             # Meta: pull latest code, summarize, & context-health snapshot
    update-acumen/SKILL.md       # Meta: sync skills from GitHub
    orientation/SKILL.md         # Audit: product identity
    defensibility/SKILL.md       # Audit: moats
    diagnose/SKILL.md            # Audit: find problems & opportunities (data-grounded)
    workshop/SKILL.md            # Ideate: diverge on solutions for one problem/opportunity
    roadmap/SKILL.md             # Craft: sequence bets
    increment/SKILL.md           # Craft: scope increment
    critique-product/            # Craft: evaluate & validate
      SKILL.md
      reference/                 # Scoring rubric + reviewer personas
    narrate/SKILL.md             # Communicate: write for audience
    changelog/SKILL.md           # Communicate: write changelog

.agents/skills/                  # agents.md spec (generic)
.claude/skills/                  # Claude Code (symlinks to .agents/)
```

## Context Files (per-project, gitignored)

| File | Maintained by | Purpose |
|------|--------------|---------|
| `.acumen.md` | `/teach-acumen` | Product context |
| `.acumen/competitors.md` | `/scout` | Living competitor map |
| `.acumen/personas.md` | `/persona` | Behavioral personas |
| `.acumen/features/` | `/features`, `/increment` | Feature map: one file per feature, index generated by the checker |
| `.acumen/features/states/` | `/features`, `/increment` | State machines: one file per lifecycle, charts and rule verdicts generated by the checker |
| `.acumen/value.md` | `/value` | Per-persona value map with proof metrics |
| `.acumen/value-chain.md` | `/teach-acumen`, `/profile`, `/diagnose`, `/workshop` | Value chain map per persona, with opportunities against extension points |
| `.acumen/sources.md` | `/teach-acumen` | Data source configuration |
| `.acumen/reports/` | `/diagnose`, `/workshop` | Point-in-time analysis reports |

### Checked-in artifacts

| File | Maintained by | Purpose |
|------|--------------|---------|
| `DESIGN.md` (root) | `/brand` | Visual identity contract for coding agents — follows the [Google DESIGN.md spec](https://github.com/google-labs-code/design.md). Checked in, not gitignored — it's a contract `/increment` and `/critique-product` consume. |

## Installation

### Claude Code

```bash
# Project-specific
cp -r .claude your-project/
cp -r .agents your-project/

# Or global
mkdir -p ~/.claude/skills
cp -r .agents/skills/* ~/.claude/skills/
```

### Other AI Tools

Copy the `.agents/skills/` directory into your tool's skill location. Skills follow the [agents.md spec](https://agents.md).

## Usage

Once installed, start with setup:

```
/teach-acumen              # One-time: gather product context
/scout                     # Build competitor map
/persona                   # Build personas
/features                  # Map features and their proofs
/features subscription states  # Map a lifecycle, check its rules, draw it
/brand                     # Build DESIGN.md visual identity contract
```

Then audit to understand where you are:

```
/orientation               # Is the product coherent?
/defensibility             # What's hard to copy?
/diagnose                  # Find problems & opportunities (data-grounded)
```

Then ideate and build:

```
/workshop                  # Diverge — many solution shapes for one problem
/roadmap                   # Sequence the work
/increment                 # Scope the chosen shape
/critique-product          # Score and validate before shipping
```

And communicate:

```
/narrate                   # Write for any audience
/changelog                 # Write a changelog
```

## Design Principles

1. **Mindset injection > workflow templates** - Skills set a thinking posture, not process steps
2. **Opinion > comprehensiveness** - "RICE doesn't ship products, judgment does"
3. **Brevity > coverage** - 50-100 lines per skill, depth in reference docs
4. **Context layer feeds everything** - Not passive storage, active inputs
5. **Vocabulary calibration** - Replace AI slop with product-fluent language
6. **Natural flow** - Skills suggest the next skill: diagnose -> workshop -> increment -> critique

## License

Apache 2.0. See [LICENSE](LICENSE).

Inspired by [Impeccable](https://github.com/pbakaus/impeccable) by Paul Bakaus.
