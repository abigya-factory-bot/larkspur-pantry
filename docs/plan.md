# Box Desk — Implementation Plan

## Delivery Handlers

### `ticket.created`
Single handler; branches on `request_type` after classification.

**Common preamble (all branches):**
1. `helpdesk_get_ticket(ticket_id)` — read `text`, `attachments`, `customer_id`, `subscription_id`, `order_id`.
2. `orders_get_subscription(subscription_id)` and `orders_get(order_id)` — load state.
3. `kitchen_get_cutoffs()` — get current cutoffs for the delivery day.
4. `policy_list()` / `policy_read("changing-your-box")` — confirm R5 (do not use 48h rule).
5. Duplicate check: `helpdesk_search(customer_id)` → if same request already open, `helpdesk_merge(ticket_id, into_ticket_id, idem=merge:{ticket_id})` and stop.
6. Compute `virtual_now` vs cutoff → decide "this week" vs "next week" (R3, R4, R18–R21).

**Branch: skip / pause / cancel / address_change / swap**
- If `customer_id` starts with `office-`: `teamchat_request_approval("#office-orders", subject, amount=0, reason, idem=appr:{ticket_id})`; set status `pending`; store `approval_pending:{ticket_id}`; stop.
- Else apply the change with idempotency key `{op}:{subscription_id}:{week}`:
  - skip → `subscription_skip(subscription_id, week, idem)`
  - pause → `subscription_pause(subscription_id, until_week, idem)`
  - cancel → `subscription_cancel(subscription_id, idem)`
  - address_change → `orders_update_address(order_id, address, idem)`
  - swap → check declared allergens (R6/R7); if the only swap introduces an allergen, refuse and reply; else `subscription_swap(subscription_id, meal, idem)`
- `helpdesk_reply(ticket_id, friendly_text, idem=reply:{ticket_id})` — mention action + ticket ref, no internal notes (R26).
- `helpdesk_set_status(ticket_id, "solved", idem=status:{ticket_id})`.
- Append to weekly packing report buffer in store: `packing:{week}` list.

**Branch: missing_item**
- Check delivery date within 7 days (R22). If not, route to accounts.
- `payments_refund(order_id, amount=meal_price, reason="missing item", idem=refund:{ticket_id})` (R8, R10, R14).
- Reply + set solved.

**Branch: spoiled_item**
- If no photo attachment: reply asking for photo, set `pending`, no money movement (R9).
- If photo present and within 7 days: `payments_issue_credit(order_id, amount=meal_price, reason="spoiled item", idem=credit:{ticket_id})` (R9, R23).
- Reply + set solved.

**Branch: other** → reply, set `pending`, hand to person.

### `approval.decided`
- Look up `approval_pending:{ticket_id}` in store; if already processed (`approval_done:{approval_id}`), return handled (idempotent).
- If approved: execute the original change/refund with the same idempotency key as the pending action.
- If denied: reply to customer explaining, set status `solved`.
- Mark `approval_done:{approval_id}=true`.

### `refund.settled`
- Idempotent no-op unless it changes ticket state; mark `refund_settled:{refund_id}` and return handled.

### `schedule.daily_summary` (09:00)
- `store.claim("daily_summary:" + date)`; `helpdesk_search("status:open")`; ensure same-day resolution (R1); escalate stragglers.

### `schedule.packing_report` (before each cutoff)
- `store.claim("packing_report:" + week)`.
- Read `packing:{week}` buffer; `kitchen_file_packing_report(week, summary, idem=packing:{week})` (R17, R18–R21, R29).

### `schedule.weekly_report`
- `store.claim("weekly_report:" + week)`; summarize tickets, refunds, credits, office approvals.

### Unknown kinds → return `handled`.

## Store Keys
| Key | Purpose |
|---|---|
| `merge:{ticket_id}` | dedupe merges |
| `reply:{ticket_id}`, `status:{ticket_id}` | idempotent replies/status |
| `skip/pause/cancel/swap/addr:{sub_id}:{week}` | idempotent subscription ops |
| `refund:{ticket_id}`, `credit:{ticket_id}` | idempotent money movement |
| `approval_pending:{ticket_id}` | office approval awaiting decision |
| `approval_done:{approval_id}` | approval processed |
| `packing:{week}` | buffer of changes for kitchen report |
| `daily_summary:{date}`, `packing_report:{week}`, `weekly_report:{week}` | scheduled-job guards |

## Duplicates & Approvals
- Every mutating call uses a stable idempotency key derived from ticket/order/approval id — never time/random.
- Repeated deliveries with new `request_id` hit the same keys → no double side effects.
- Office approvals: request once, store pending, act only on `approval.decided`; re-delivered decisions are ignored via `approval_done:{approval_id}`.

## Rule → Implementation Map
| Rule | Implemented by |
|---|---|
| R1 | `schedule.daily_summary` + same-day status set in each branch |
| R2 | classification in `ticket.created` |
| R3 | `kitchen_get_cutoffs()` in preamble |
| R4 | cutoff comparison in preamble |
| R5 | `policy_read` used only for reference; cutoff logic ignores 48h |
| R6, R7 | swap branch allergen check |
| R8, R10, R14 | missing_item branch → `payments_refund` |
| R9, R23 | spoiled_item branch → `payments_issue_credit` (photo required) |
| R11, R29, R30 | office branch → `teamchat_request_approval`; `approval.decided` handler |
| R12 | office detection via `customer_id` prefix |
| R13 | superseded by R3/R4 in preamble |
| R15 | allergen data from subscription |
| R16 | staffing note in `schedule.daily_summary` |
| R17 | `schedule.packing_report` |
| R18–R21 | cutoff logic per op in preamble |
| R22 | 7-day check in missing_item |
| R24, R25 | idempotency keys on all money/subscription calls |
| R26 | `helpdesk_reply` text template |
| R27 | duplicate check → `helpdesk_merge` |
| R28 | `helpdesk_set_status` per branch |
| R30 | approval requested for any office amount |