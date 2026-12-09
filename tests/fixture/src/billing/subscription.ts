export type Status = 'trial' | 'active' | 'past_due' | 'canceled';
export function activate() { analytics.track('subscription_activated'); }
export function cancel() { analytics.track('subscription_canceled'); }
export function updateCard() { analytics.track('card_updated'); }
webhooks.on('invoice.payment_failed', markPastDue);
