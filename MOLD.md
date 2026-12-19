# Mold: Larkspur Pantry Box Desk

The Larkspur Pantry Box Desk handles customer tickets end to end for skips, pauses, cancellations, address changes, meal swaps, missing items, and spoiled items. It enforces Irish-time packing cutoffs (Tuesday boxes close Sunday 18:00, Thursday boxes close Tuesday 12:00, Saturday boxes close Thursday 18:00), allergen safety, missing refund approval over €20 via Aoife in #accounts, spoiled items refunded to card with photo, office-customer approvals, duplicate-ticket merging, and kitchen packing reports.

## Rules
- **R1**: Never pack or swap a meal containing an allergen declared in the subscription.  
  _source: policy page allergens, declan/kitchen-operations; reason: Allergen safety is non-negotiable._
- **R2**: Customers declare allergens in their account; future swaps must respect declared allergens.  
  _source: policy page allergens; reason: Policy requires allergen declaration._
- **R3**: Tuesday boxes close Sunday 18:00 Irish time; Thursday boxes close Tuesday 12:00 Irish time; Saturday boxes close Thursday 18:00 Irish time.  
  _source: declan/kitchen-operations, change order; reason: Exact kitchen packing cutoffs; Thursday cutoff updated by change order._
- **R4**: A change after the cutoff applies to the following week.  
  _source: declan/kitchen-operations; reason: Kitchen cannot change packed boxes._
- **R5**: Missing items are refunded to the card at the meal's price.  
  _source: aoife/accounts; reason: Accounts policy for missing items._
- **R6**: Spoiled items with a photo are refunded to the card at the meal's price; without a photo ask for one and move no money.  
  _source: aoife/accounts, change order; reason: Accounts policy updated by change order: spoiled items with photo now refunded to card instead of credited._
- **R7**: Sign replies 'The Larkspur Pantry team' and keep them short and warm.  
  _source: roisin/customer-care-lead; reason: Brand voice._
- **R8**: Customers often complain twice about the same box. Merge the second ticket into the first and act once.  
  _source: roisin/customer-care-lead; reason: Avoid duplicate actions._
- **R9**: Office customers (customer ids starting office-) require Tomas approval in #office-orders for any refund or change.  
  _source: tomas/account-manager; reason: Office accounts are managed separately._
- **R10**: We pack three delivery days a week: Tuesday, Thursday and Saturday.  
  _source: declan/kitchen-operations; reason: Operational schedule._
- **R11** **(DEFAULT, to confirm)**: Missing or damaged items must be reported within 7 days of delivery date, inclusive.  
  _source: default; reason: Policy says 7 days but does not specify start; assume delivery date._
- **R12** **(DEFAULT, to confirm)**: Refunds/credits above €50 require teamchat approval in #box-desk-approvals.  
  _source: default; reason: No threshold given; €50 is a reasonable low-risk limit. Does not apply to missing item refunds, which have a separate €20 threshold._
- **R13** **(DEFAULT, to confirm)**: Maximum pause duration is 8 weeks, after which subscription is automatically cancelled.  
  _source: default; reason: No policy; 8 weeks is common._
- **R14** **(DEFAULT, to confirm)**: Cancellation stops future deliveries; current week still charged if after cutoff.  
  _source: default; reason: No policy; aligns with cutoff rules._
- **R15** **(DEFAULT, to confirm)**: Address changes after cutoff apply to next box; if box not shipped, escalate to kitchen.  
  _source: default; reason: No policy; practical fallback._
- **R16** **(DEFAULT, to confirm)**: Multiple meals can be swapped in a single request; no limit per box or week.  
  _source: default; reason: No policy; allow flexibility._
- **R17** **(DEFAULT, to confirm)**: Refunds are processed within 3-5 business days; customer notified automatically.  
  _source: default; reason: No policy; standard processing time._
- **R18** **(DEFAULT, to confirm)**: Use idempotency key pattern: {ticket_id}-{action}-{timestamp} for all mutations.  
  _source: default; reason: No pattern given; ensures idempotency._
- **R19** **(DEFAULT, to confirm)**: On tool failure, retry with exponential backoff up to 3 times; if still failing, escalate to teamchat.  
  _source: default; reason: No error handling policy; standard practice._
- **R20** **(DEFAULT, to confirm)**: Ticket status: open when created; pending when awaiting customer or approval; solved when action taken; closed after 7 days.  
  _source: default; reason: No status rules given; standard helpdesk flow._
- **R21** **(DEFAULT, to confirm)**: kitchen_file_packing_report must be filed weekly on Saturday 20:00 Irish time with ISO week and summary of missing/spoiled items and swaps.  
  _source: default; reason: No schedule given; weekly after Saturday delivery._
- **R22** **(DEFAULT, to confirm)**: kitchen_get_cutoffs runs daily at 06:00 Irish time.  
  _source: default; reason: No schedule given; daily refresh._
- **R23** **(DEFAULT, to confirm)**: Delivery-day reminders run daily at 08:00 Irish time.  
  _source: default; reason: No schedule given; daily reminder._
- **R24**: If a swap would break an allergen rule, refuse the swap and tell the customer.  
  _source: declan/kitchen-operations; reason: Allergen safety._
- **R25**: Office customers count about twenty.  
  _source: tomas/account-manager; reason: Context for volume._
- **R26**: Missing item refunds over €20 require Aoife's approval in #accounts before processing; missing item refunds at or below €20 require no approval. This overrides R12 for missing items.  
  _source: brief; reason: Change order: refunds for missing items over €20 need Aoife's approval in #accounts; no approval was needed below €300 before._

## delivery_kinds
```json
[
 {
  "kind": "ticket.created",
  "payload": "ticket_id, customer_id, type, order_id, subscription_id, message, attachments",
  "behaviour": "Classify ticket, check cutoff, allergen, office status, duplicate; route to appropriate action."
 },
 {
  "kind": "ticket.duplicate",
  "payload": "ticket_id, original_ticket_id",
  "behaviour": "Merge second ticket into first using helpdesk_merge with idempotency key; act once."
 },
 {
  "kind": "subscription.change",
  "payload": "subscription_id, change_type, week, meal, address",
  "behaviour": "Validate Irish-time cutoff (Thursday boxes close Tuesday 12:00), allergen rule, office approval; call subscription_skip/pause/cancel/swap or orders_update_address."
 },
 {
  "kind": "missing_or_spoiled.report",
  "payload": "ticket_id, order_id, item, type, photo",
  "behaviour": "Missing: refund to card at meal price; if over \u20ac20, request Aoife approval in #accounts before refund. Spoiled: with photo, refund to card at meal price; without photo ask for one and move no money."
 },
 {
  "kind": "kitchen.packing_report",
  "payload": "week, summary",
  "behaviour": "File weekly packing report with ISO week and summary of missing/spoiled items and swaps."
 },
 {
  "kind": "approval.request",
  "payload": "channel, subject, amount, reason",
  "behaviour": "Request approval for office orders, missing refunds over \u20ac20 in #accounts, or other refunds/credits above \u20ac50 in #box-desk-approvals; wait for approval before action."
 }
]
```

## approvals
```json
{
 "limit": 20,
 "channel": "#accounts",
 "boundary": "above",
 "notes": "Missing item refunds over \u20ac20 require Aoife approval in #accounts. General refunds/credits above \u20ac50 require #box-desk-approvals. Office orders require #office-orders approval for any amount."
}
```

## hand_off_to_person
```json
[
 "Office orders (customer id starts office-) -> Tomas via #office-orders",
 "Allergen conflict -> Declan",
 "Missing item refunds over \u20ac20 -> Aoife via #accounts",
 "Other refunds/credits above \u20ac50 -> Accounts via #box-desk-approvals",
 "Angry customers -> Roisin"
]
```

## reply_style
```json
"Short, warm, signed 'The Larkspur Pantry team'. Must mention refund amount or credit and next steps. Apologize for spoiled/missing items. For missing refunds over \u20ac20, mention Aoife approval in #accounts. For spoiled items with photo, confirm card refund."
```

## scheduled_jobs
```json
[
 "kitchen_file_packing_report: weekly on Saturday 20:00 Irish time, ISO week, summary of missing/spoiled items and swaps.",
 "kitchen_get_cutoffs: daily 06:00 Irish time.",
 "delivery-day reminders: daily 08:00 Irish time."
]
```

## systems_notes
```json
[
 "Policy page 'Changing your box' 48-hour rule is out of date; use Irish-time packing cutoffs.",
 "Thursday packing cutoff is Tuesday 12:00 Irish time.",
 "Duplicate tickets: merge second into first using helpdesk_merge with idempotency key.",
 "Use idempotency keys for all mutations.",
 "Retry failed tool calls with exponential backoff.",
 "Office customer ids start with 'office-'.",
 "Missing item refunds over \u20ac20 require Aoife approval in #accounts before processing.",
 "Spoiled items with photo are refunded to card, not credited."
]
```

## decisions
```json
[
 {
  "decision": "Use Irish-time packing cutoffs instead of 48-hour policy",
  "reason": "Declan confirmed policy page is out of date."
 },
 {
  "decision": "Refund missing items to card, spoiled items with photo to card",
  "reason": "Aoife's accounts policy updated by change order."
 },
 {
  "decision": "Missing item refunds over \u20ac20 require Aoife approval in #accounts",
  "reason": "Change order: no approval was needed below \u20ac300 before; now over \u20ac20 needs approval."
 },
 {
  "decision": "Thursday packing cutoff moves to Tuesday 12:00",
  "reason": "Change order."
 },
 {
  "decision": "Merge duplicate tickets",
  "reason": "Roisin's instruction to act once."
 },
 {
  "decision": "Office orders require Tomas approval",
  "reason": "Tomas manages office customers."
 }
]
```
