# Billing settings

Lets a weekly reporter start paying, update a card, or cancel.

- lifecycle: shipping
- owner: unowned

## Serves
- persona: `weekly-reporter`

## How users reach it
- file: `src/billing/subscription.ts`

## What proves it works
- test: none
- event: `subscription_activated`
- metric: `paid-conversion`

## Gotchas
- Card updates are async; the status changes after the webhook.
