# Larkspur Pantry Box Desk — Implementation Plan

## Shared helpers
- `idem(ticket_id, action, stable_id)`: build `{ticket_id}-{action}-{stable_id}`. Use stable IDs (order, item, week, approval), never wall-clock time. Wraps R18 while respecting platform “no time/random”.
- `retry_tool(fn)`: exponential backoff max 3; on final failure `teamchat_post` escalation. R19.
- `reply(ticket_id, text)`: short/warm, signed `The Larkspur Pantry team`. R7.
- `set_status(ticket_id, status)`: open/pending/solved/closed. R20.
- `office_customer(customer_id)`: `customer_id.startswith("office-")`. R9, R25.
- `check_allergen(subscription, meal)`: returns conflict/ok. R1, R2, R24.
- `cutoff_effective_week(delivery_day, virtual_now)`: Irish-time cutoffs; after cutoff → next week. R3, R4, R10.
- `validate_report_window(order, virtual_now)`: ≤ 7 days inclusive. R11.
- `require_approval_if_needed(ticket_id, customer_id, amount, action, params)`: office → `#office-orders`; >€50 → `#box-desk-approvals`. R9, R12.

## Handlers

### `ticket.created`
1. `store.claim("event:ticket.created:{ticket_id}")`; if seen return handled.
2. `helpdesk_get_ticket(ticket_id)`.
3. If `office_customer(customer_id)`, mark office.
4. `helpdesk_search` for same customer/order/subscription open ticket. If duplicate: `helpdesk_merge(ticket_id, into=original, idem(...))`; store `duplicate:{ticket_id}=original`; act once on original.
5. Classify:
   - subscription change → `handle_subscription_change`
   - missing/spoiled → `handle_missing_or_spoiled_report`
   - else route/ask person.
6. `set_status`; `reply` if customer-facing.

Store: `event:ticket.created:{ticket_id}`, `ticket:{ticket_id}:state`, `duplicate:{ticket_id}`, `action_done:{original_ticket_id}:{action_key}`.

### `ticket.duplicate`
1. `store.claim("event:ticket.duplicate:{ticket_id}:{original_ticket_id}")`.
2. `helpdesk_get_ticket` both.
3. `helpdesk_merge(ticket_id, into_ticket_id=original_ticket_id, idempotency_key=idem(ticket_id,"merge",original_ticket_id))`.
4. `set_status(ticket_id, solved)`.
5. Process original ticket’s action only if `action_done:{original_ticket_id}:{action_key}` absent.
6. `reply` on original if needed.

Store: `duplicate:{ticket_id}`, `action_done:{original_ticket_id}:{action_key}`.

### `subscription.change`
1. `store.claim("event:subscription.change:{subscription_id}:{change_type}:{week}:{meal}:{address}")`.
2. `orders_get_subscription(subscription_id)`.
3. `kitchen_get_cutoffs()` + `cutoff_effective_week`.
4. If swap: `check_allergen`; if conflict, refuse, `reply`, `set_status(solved)`. R1, R2, R24.
5. If office or amount >€50: `teamchat_request_approval`; store `approval:{approval_id}` pending; `set_status(pending)`; wait for `approval.decided`. R9, R12.
6. Execute:
   - skip → `subscription_skip`
   - pause → validate ≤8 weeks; `subscription_pause`; if >8 weeks auto-cancel. R13
   - cancel → `subscription_cancel`; current week still charged if after cutoff. R14
   - swap → `subscription_swap`; support multiple meals. R16
   - address → `orders_update_address`; after cutoff → next box; if not shipped, escalate kitchen. R15
7. `reply` with effective week; `set_status(solved/pending)`.

Store: `event:subscription.change:*`, `approval:{approval_id}`, `pending_action:{ticket_id}`.

### `missing_or_spoiled.report`
1. `store.claim("event:missing_or_spoiled:{ticket_id}:{order_id}:{item}:{type}")`.
2. `helpdesk_get_ticket`, `orders_get`, `payments_get`.
3. `validate_report_window`; if too late, `reply`, no money. R11.
4. Missing:
   - amount = meal price.
   - `require_approval_if_needed`.
   - `payments_refund`; `reply` apologize + amount + 3–5 days. R5, R17.
5. Spoiled:
   - no photo → ask photo, no money, `set_status(pending)`. R6.
   - with photo → `payments_issue_credit`; approval if needed; `reply` apologize + credit. R6.
6. `set_status(solved/pending)`.

Store: `event:missing_or_spoiled:*`, `approval:{approval_id}`, `pending_action:{ticket_id}`.

### `kitchen.packing_report`
1. `store.claim("job:kitchen_file_packing_report:{week}")`.
2. Build ISO-week summary from store: missing/spoiled/swaps.
3. `kitchen_file_packing_report(week, summary, idem("kitchen", "packing_report", week))`.

Store: `job:kitchen_file_packing_report:{week}`, `report:{week}`.

### `approval.request`
1. `store.claim("event:approval.request:{channel}:{subject}:{amount}:{reason}")`.
2. `teamchat_request_approval(channel, subject, amount, reason, idem(...))`.
3. Store `approval:{approval_id}` pending; `set_status(ticket, pending)`.

Store: `approval:{approval_id}`, `pending_action:{ticket_id}`.

### `approval.decided`
1. `store.claim("event:approval.decided:{approval_id}:{decision}")`; if already processed return handled.
2. `teamchat_get_approval(approval_id)`.
3. If approved: load `pending_action:{ticket_id}`; execute exact action with `idem(ticket, action, approval_id)`.
4. If denied: `reply` politely; no action.
5. Update `approval:{approval_id}=decided`; `set_status(solved)`.

Store: `approval:{approval_id}`, `pending_action:{ticket_id}`, `action_done:{ticket_id}:{action_key}`.

### `refund.settled`
1. `store.claim("event:refund.settled:{refund_id}")`.
2. Update `refund:{refund_id}`. Optional `reply` if customer notification needed.

### `schedule.*`
- `schedule.packing_report` / weekly report → `kitchen_file_packing_report` once per ISO week. R21.
- `schedule.kitchen_get_cutoffs` → `kitchen_get_cutoffs()` once daily. R22.
- `schedule.delivery_reminders` → send reminders once daily. R23.
- Use `store.claim("job:{job}:{period}")`.

### `unknown`
Return handled.

## Duplicates & approvals
- **Duplicates:** second ticket merged into first with `helpdesk_merge`; store `duplicate:{ticket_id}` and `action_done:{original_ticket_id}:{action_key}` so side effects run once. Repeated `ticket.duplicate` returns handled.
- **Approvals:** request via `teamchat_request_approval`; store `approval:{approval_id}` pending and `pending_action:{ticket_id}`. `approval.decided` can repeat; check store first. Approved → execute with approval-id idempotency key. Denied → reply, no mutation. Office always `#office-orders`; >€50 always `#box-desk-approvals`.

## Rule map
| Rule | Implemented by |
|---|---|
| R1 | `check_allergen` in `handle_subscription_change` |
| R2 | `check_allergen` / `orders_get_subscription` |
| R3 | `cutoff_effective_week` / `kitchen_get_cutoffs` |
| R4 | `cutoff_effective_week` |
| R5 | `handle_missing_or_spoiled_report` → `payments_refund` |
| R6 | `handle_missing_or_spoiled_report` → `payments_issue_credit` / ask photo |
| R7 | `reply` / `helpdesk_reply` |
| R8 | `handle_ticket_duplicate`, `handle_ticket_created`, `helpdesk_merge` |
| R9 | `require_approval_if_needed` / `office_customer` → `#office-orders` |
| R10 | `cutoff_effective_week`, `handle_schedule` |
| R11 | `validate_report_window` |
| R12 | `require_approval_if_needed` → `#box-desk-approvals` |
| R13 | `handle_subscription_change` pause validation |
| R14 | `handle_subscription_change` cancel logic |
| R15 | `handle_subscription_change` address logic + kitchen escalation |
| R16 | `handle_subscription_change` swap loop |
| R17 | `reply` + `payments_refund` |
| R18 |