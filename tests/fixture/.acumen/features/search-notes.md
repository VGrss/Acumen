# Search notes

Lets a weekly reporter find a past note by title or body text and open it.

- lifecycle: shipping
- owner: @dana

## Serves
- persona: `weekly-reporter`

## How users reach it
- route: `/search` — toolbar "Search" button
- nav: `Search`

## What proves it works
- test: `e2e/search.spec.ts`
- event: `search_performed`
- metric: `search-success-rate`

## Gotchas
- Results are debounced; wait for the list, not a fixed sleep.
