# Mold: Box Desk

A ticket-handling desk for a meal-box subscription business that processes skip, pause, cancel, address change, meal swap, and missing/spoiled item complaints end to end. It enforces kitchen packing cutoffs, allergen safety, refund and credit rules, and office-customer approvals, while keeping the kitchen and accounts systems correct.

## Rules
- **R1**: Every customer ticket must be sorted the same day it is received.  
  _source: roisin/customer-care-lead; reason: Customer care lead stated same-day resolution is the goal._
- **R2**: Most tickets are skips, pauses and address changes; a few are complaints.  
  _source: roisin/customer-care-lead; reason: Used to prioritise and classify incoming tickets._
- **R3**: Each delivery day has a packing cutoff in Irish time: Tuesday boxes close Sunday 18:00, Thursday boxes close Tuesday 18:00, Saturday boxes close Thursday 18:00.  
  _source: declan/kitchen-operations; reason: Kitchen operations gave exact cutoffs; the policy page saying 48 hours is out of date._
- **R4**: A change made after the packing cutoff applies to the following week, not the current box.  
  _source: declan/kitchen-operations; reason: Kitchen operations rule for late changes._
- **R5**: The 'Changing your box' policy page saying 48 hours is out of date and must not be used for cutoff decisions.  
  _source: declan/kitchen-operations; reason: Kitchen operations explicitly superseded the policy page._
- **R6**: Never swap a meal into one that contains an allergen the subscription declares.  
  _source: declan/kitchen-operations; reason: Allergen safety rule from kitchen operations._
- **R7**: If the only available swap would introduce a declared allergen, refuse the swap and tell the customer.  
  _source: declan/kitchen-operations; reason: Kitchen operations exception handling for allergen-safe swaps._
- **R8**: Missing items are refunded to the card at the meal's price.  
  _source: aoife/accounts; reason: Accounts rule for missing item compensation._
- **R9**: Spoiled items get store credit for the meal, and only with a photo; without a photo ask for one and move no money.  
  _source: aoife/accounts; reason: Accounts rule for spoiled item compensation and evidence requirement._
- **R10**: Most refunds are a single missing meal, about twelve euro.  
  _source: aoife/accounts; reason: Typical refund amount for missing meal._
- **R11**: Office customers (customer ids starting office-) are managed by the account manager: any refund or change on an office order needs approval in #office-orders first.  
  _source: tomas/account-manager; reason: Account manager owns office customers and requires approval before refunds or changes._
- **R12**: About twenty office customers order every week.  
  _source: tomas/account-manager; reason: Volume context for office customer handling._
- **R13**: Customers can skip, pause or change their box up to 48 hours before their delivery day according to the policy page, but this is superseded by the kitchen cutoffs in R3.  
  _source: policy page changes; reason: Policy page states 48 hours, but kitchen operations confirmed it is out of date._
- **R14**: Missing or damaged items are refunded to the card; contact us within 7 days.  
  _source: policy page changes; reason: Policy page states refund window and method for missing/damaged items._
- **R15**: Tell us your allergens in your account; we never pack a meal containing one of them.  
  _source: policy page allergens; reason: Policy page states allergen declaration and packing rule._
- **R16**: Sunday evenings bring the most tickets, mostly about Monday deliveries and subscriptions.  
  _source: roisin/customer-care-lead; reason: Staffing and scheduling insight from customer care lead._
- **R17** **(DEFAULT, to confirm)**: The kitchen learns about skips, pauses, and missing items through the packing list and reports; no direct ticket feed is specified.  
  _source: default; reason: No interviewee answered how the kitchen learns about skips or missing items; assumed via packing list and reports._
- **R18** **(DEFAULT, to confirm)**: Address changes must be applied to the order before the packing cutoff for the delivery day; after cutoff they apply to the following week.  
  _source: default; reason: No explicit address change rule given; inferred from general cutoff rule R3/R4._
- **R19** **(DEFAULT, to confirm)**: Cancellations must be processed before the packing cutoff for the delivery day; after cutoff the cancellation applies to the following week.  
  _source: default; reason: No explicit cancellation cutoff rule given; inferred from general cutoff rule R3/R4._
- **R20** **(DEFAULT, to confirm)**: Pauses must be processed before the packing cutoff for the delivery day; after cutoff the pause applies to the following week.  
  _source: default; reason: No explicit pause cutoff rule given; inferred from general cutoff rule R3/R4._
- **R21** **(DEFAULT, to confirm)**: Swaps must be processed before the packing cutoff for the delivery day; after cutoff the swap applies to the following week.  
  _source: default; reason: No explicit swap cutoff rule given; inferred from general cutoff rule R3/R4._
- **R22** **(DEFAULT, to confirm)**: Refunds for missing items must be requested within 7 days of delivery; after 7 days, no refund unless approved by accounts.  
  _source: default; reason: Policy page states 7 days but no explicit enforcement rule; assumed strict window with escalation._
- **R23** **(DEFAULT, to confirm)**: Store credit for spoiled items must be requested within 7 days of delivery; after 7 days, no credit unless approved by accounts.  
  _source: default; reason: Policy page states 7 days for missing/damaged; assumed same for spoiled items._
- **R24** **(DEFAULT, to confirm)**: All refunds and credits require an idempotency key to prevent duplicate money movement.  
  _source: default; reason: System quirk: tools require idempotency keys; assumed mandatory for all money operations._
- **R25** **(DEFAULT, to confirm)**: All subscription changes (skip, pause, cancel, swap) require an idempotency key to prevent duplicate changes.  
  _source: default; reason: System quirk: tools require idempotency keys; assumed mandatory for all subscription operations._
- **R26** **(DEFAULT, to confirm)**: When replying to a customer, use a friendly, concise tone, mention the specific action taken, and include the ticket reference; do not include internal notes.  
  _source: default; reason: No reply style given; assumed standard customer service tone._
- **R27** **(DEFAULT, to confirm)**: If a ticket is a duplicate of an existing ticket, merge it into the original ticket using helpdesk_merge with an idempotency key.  
  _source: default; reason: System quirk: helpdesk_merge exists; assumed duplicate handling._
- **R28** **(DEFAULT, to confirm)**: If a ticket is resolved, set status to solved; if awaiting customer response, set to pending; if closed, set to closed.  
  _source: default; reason: System quirk: helpdesk_set_status exists; assumed standard status flow._
- **R29**: For office customer refunds or changes, request approval in #office-orders via teamchat_request_approval before acting.  
  _source: tomas/account-manager; reason: Account manager requires approval in #office-orders for office orders._
- **R30** **(DEFAULT, to confirm)**: The approval limit for office customer refunds or changes is not specified; assume any amount requires approval.  
  _source: default; reason: No limit given; assumed all office refunds/changes need approval._
- **R31**: Refunds for missing items over €20 require Aoife's approval in #accounts before processing; refunds of €20 or less do not require approval.  
  _source: change order; reason: Change order introduces approval threshold for missing item refunds._
- **R32**: Spoiled items with a photo are refunded to the card instead of credited; without a photo, ask for one and move no money.  
  _source: change order; reason: Change order changes spoiled item compensation method from store credit to card refund._
- **R33**: Thursday's packing cutoff moves to Tuesday 12:00; Tuesday boxes close Sunday 18:00 and Saturday boxes close Thursday 18:00 remain unchanged.  
  _source: change order; reason: Change order updates Thursday cutoff time._

## delivery_kinds
```json
[
 {
  "kind": "ticket.created",
  "payload": "ticket_id, customer_id, subscription_id, order_id, request_type (skip|pause|cancel|address_change|swap|missing_item|spoiled_item|other), message_text, attachments",
  "behaviour": "Classify the ticket, look up the subscription and order, apply the matching rules, and either resolve automatically or route to the right person/system."
 }
]
```

## approvals
```json
{
 "limit": 20,
 "channel": "#accounts",
 "boundary": "above",
 "notes": "Missing item refunds over \u20ac20 require Aoife's approval in #accounts. Office customer refunds or changes still require approval in #office-orders regardless of amount."
}
```

## hand_off_to_person
```json
[
 "Office customer refunds or changes: route to account manager (tomas) via #office-orders approval.",
 "Missing item refunds over \u20ac20: route to Aoife via #accounts approval.",
 "Allergen-related swap refusals: inform customer, no hand-off needed.",
 "Spoiled item without photo: ask customer for photo, no money movement.",
 "Kitchen packing list changes: file packing report to kitchen."
]
```

## reply_style
```json
"Friendly, concise, professional. Mention the specific action taken (e.g., 'Your box has been skipped for next week'). Include ticket reference. Do not include internal notes or approval details. Signature: 'The Box Desk Team'."
```

## scheduled_jobs
```json
[
 "Daily at 09:00: review open tickets and ensure same-day resolution.",
 "Sunday evening: expect high ticket volume for Monday deliveries; ensure staffing.",
 "Before each packing cutoff (Sunday 18:00, Tuesday 12:00, Thursday 18:00): apply all pending changes to packing list.",
 "Weekly: file packing report for the week with summary of changes and issues."
]
```

## systems_notes
```json
[
 "All write operations require an idempotency key to prevent duplicates.",
 "helpdesk_merge requires idempotency_key.",
 "helpdesk_reply requires idempotency_key.",
 "helpdesk_set_status requires idempotency_key.",
 "kitchen_file_packing_report requires idempotency_key.",
 "orders_update_address requires idempotency_key.",
 "payments_issue_credit requires idempotency_key.",
 "payments_refund requires idempotency_key.",
 "subscription_cancel requires idempotency_key.",
 "subscription_pause requires idempotency_key.",
 "subscription_skip requires idempotency_key.",
 "subscription_swap requires idempotency_key.",
 "teamchat_post requires idempotency_key.",
 "teamchat_request_approval requires idempotency_key.",
 "report_change_live requires order_id, version; commit_sha and endpoints optional.",
 "mark_build_complete requires order_id; release optional."
]
```

## decisions
```json
[
 {
  "decision": "Use kitchen cutoffs (R3, R33) instead of policy page 48 hours (R13) for all change deadlines.",
  "reason": "Kitchen operations explicitly stated the policy page is out of date."
 },
 {
  "decision": "Refuse swaps that would introduce a declared allergen (R7).",
  "reason": "Allergen safety is non-negotiable per kitchen operations."
 },
 {
  "decision": "Require photo for spoiled item refund (R32).",
  "reason": "Accounts rule to prevent fraud."
 },
 {
  "decision": "Require approval for all office customer refunds/changes (R11, R29).",
  "reason": "Account manager owns office customers and requires approval."
 },
 {
  "decision": "Assume all money and subscription operations require idempotency keys (R24, R25).",
  "reason": "Tools require them; prevents duplicates."
 },
 {
  "decision": "Require Aoife's approval for missing item refunds over \u20ac20 (R31).",
  "reason": "Change order introduces approval threshold."
 }
]
```
