# Value Map

_Last updated: 2026-12-09_

## North Star

- **Metric**: `search-success-rate`

## Metrics

| ID | Metric | Source | Event |
|----|--------|--------|-------|
| `search-success-rate` | Searches that end with a note opened | PostHog | `search_performed` |
| `paid-conversion` | Trials that become paying | PostHog | `subscription_activated` |

## Value by Persona

### Weekly Reporter

- **Value delivered**: finds last week's numbers in seconds
- **North star proxy**: `search-success-rate`
- **Leading usage metrics**:
  | Metric | What it signals | Current | Target | Status |
  |--------|----------------|---------|--------|--------|
  | `paid-conversion` | the reporter keeps paying for it | 18% | 25% | Warning |

## Value Confidence Matrix

| Persona | Value Claimed | Metric Exists | Data Available | Trend Healthy | Confidence |
|---------|--------------|---------------|----------------|---------------|------------|
| Weekly Reporter | yes | yes | yes | unknown | Likely |
