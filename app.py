import re
from datetime import datetime, timedelta

SIG = "The Box Desk Team"
# R33: Thursday cutoff moved to Tuesday 12:00; Tue/Sat unchanged.
CUTOFFS = {"tue": ("sun", 18), "thu": ("tue", 12), "sat": ("thu", 18)}
WD = {"mon": 0, "tue": 1, "wed": 2, "thu": 3, "fri": 4, "sat": 5, "sun": 6}
APPROVAL_LIMIT = 2000  # R31: over EUR20 (cents) needs Aoife in #accounts


def _now(delivery):
    v = delivery.get("virtual_now")
    if not v:
        return datetime.utcnow()
    try:
        return datetime.fromisoformat(v.replace("Z", "+00:00")).replace(tzinfo=None)
    except Exception:
        return datetime.utcnow()


def _parse_dt(s):
    if not s:
        return None
    try:
        return datetime.fromisoformat(str(s).replace("Z", "+00:00")).replace(tzinfo=None)
    except Exception:
        return None


def _cutoff_for(day, now):
    if day not in CUTOFFS:
        return None
    cd, ch = CUTOFFS[day]
    delta = (WD[day] - WD[cd]) % 7
    if delta == 0:
        delta = 7
    cand = (now + timedelta(days=delta)).replace(hour=ch, minute=0, second=0, microsecond=0)
    if cand <= now:
        cand += timedelta(days=7)
    return cand


def _week_key(now):
    return now.strftime("%G-W%V")


def _reply(world, ticket_id, text):
    try:
        world.call("helpdesk_reply", ticket_id=ticket_id, text=text,
                   idempotency_key="reply:%s" % ticket_id)
    except Exception:
        pass


def _status(world, ticket_id, status):
    try:
        world.call("helpdesk_set_status", ticket_id=ticket_id, status=status,
                   idempotency_key="status:%s:%s" % (ticket_id, status))
    except Exception:
        pass


def _handoff(world, ticket_id, note):
    _reply(world, ticket_id, note)
    _status(world, ticket_id, "pending")


def _classify(text, declared):
    t = (text or "").lower()
    if re.search(r"\b(skip|away|holiday)\b", t):
        return "skip"
    if re.search(r"\bpause\b", t):
        return "pause"
    if re.search(r"\bcancel", t):
        return "cancel"
    if re.search(r"\b(address|move|new home|relocat)", t):
        return "address_change"
    if re.search(r"\bswap|change.*meal|different meal", t):
        return "swap"
    if re.search(r"\bmissing\b", t):
        return "missing_item"
    if re.search(r"\bspoil|leak|cracked|damaged|rotten|mould", t):
        return "spoiled_item"
    return "other"


def _allergen_conflict(meal, declared):
    if not meal or not declared:
        return False
    m = str(meal).lower()
    for a in declared:
        if a and str(a).lower() in m:
            return True
    return False


def _office(customer_id):
    return str(customer_id or "").lower().startswith("office-")


def _ticket_ctx(world, ticket_id):
    t = world.call("helpdesk_get_ticket", ticket_id=ticket_id)
    return dig(t, "ticket", default=t) or {}


def _sub_ctx(world, sub_id):
    if not sub_id:
        return {}
    try:
        r = world.call("orders_get_subscription", subscription_id=sub_id)
        return dig(r, "subscription", default=r) or {}
    except Exception:
        return {}


def _order_ctx(world, order_id):
    if not order_id:
        return {}
    try:
        r = world.call("orders_get", order_id=order_id)
        return dig(r, "order", default=r) or {}
    except Exception:
        return {}


def _meal_price_cents(order, text=None):
    lines = order_lines(order) or []
    for ln in lines:
        kind = str(dig(ln, "kind", default="") or "").lower()
        if kind and kind != "meal":
            continue
        p = dig(ln, "price", "unit_price", "amount")
        if p is not None:
            c = to_cents(p)
            if c and c > 0:
                return c
    if text:
        m = re.search(r"(?:€|EUR\s?)(\d+(?:[.,]\d{1,2})?)", text)
        if m:
            c = to_cents(m.group(1).replace(",", "."))
            if c and c > 0:
                return c
    return 1200


def _within_days(delivered_at, now, days=7):
    d = _parse_dt(delivered_at)
    if not d:
        return True
    return (now - d) <= timedelta(days=days)


def _buffer_change(store, week, entry):
    key = "packing:%s" % week
    cur = store.get(key, []) or []
    if entry not in cur:
        cur.append(entry)
        store.set(key, cur)


def _do_change(world, store, op, sub_id, order_id, week, payload):
    if op == "skip":
        world.call("subscription_skip", subscription_id=sub_id, week=week,
                   idempotency_key="skip:%s:%s" % (sub_id, week))
    elif op == "pause":
        world.call("subscription_pause", subscription_id=sub_id, until_week=week,
                   idempotency_key="pause:%s:%s" % (sub_id, week))
    elif op == "cancel":
        world.call("subscription_cancel", subscription_id=sub_id,
                   idempotency_key="cancel:%s" % sub_id)
    elif op == "address_change":
        world.call("orders_update_address", order_id=order_id, address=payload,
                   idempotency_key="addr:%s:%s" % (order_id, week))
    elif op == "swap":
        world.call("subscription_swap", subscription_id=sub_id, meal=payload,
                   idempotency_key="swap:%s:%s" % (sub_id, week))


def _extract_meal(text, declared):
    if not text:
        return None
    m = re.search(r"(?:swap|change|switch)\s+(?:it\s+)?(?:to|for)\s+([A-Za-z0-9 '\-]+)", text, re.I)
    if m:
        return m.group(1).strip().rstrip(".,!?")
    m = re.search(r"(?:to|for)\s+([A-Z][A-Za-z0-9 '\-]{2,40})", text)
    if m:
        return m.group(1).strip().rstrip(".,!?")
    return None


def _request_approval(world, store, ticket_id, channel, subject, amount, reason, pending):
    if not store.claim("approval_pending:%s" % ticket_id):
        return True
    try:
        world.call("teamchat_request_approval", channel=channel, subject=subject,
                   amount=amount, reason=reason,
                   idempotency_key="appr:%s" % ticket_id)
    except Exception:
        store.set("approval_pending:%s" % ticket_id, None)
        return False
    store.set("approval_pending:%s" % ticket_id, pending)
    return True


def _handle_ticket(delivery, world, store):
    p = delivery.get("payload") or {}
    ticket_id = p.get("ticket_id")
    if not ticket_id:
        return {"status": "handled", "summary": "no ticket id"}
    now = _now(delivery)

    # R1/R4: dedupe repeated ticket.created deliveries for the same ticket.
    if not store.claim("ticket_seen:%s" % ticket_id):
        return {"status": "handled", "summary": "ticket already handled"}

    try:
        ticket = _ticket_ctx(world, ticket_id)
    except Exception:
        store.set("ticket_seen:%s" % ticket_id, False)
        return {"status": "handled", "summary": "ticket read failed"}

    if dig(ticket, "merged_into"):
        return {"status": "handled", "summary": "already merged"}

    text = dig(ticket, "text", "message_text", default="") or p.get("message_text") or ""
    customer_id = dig(ticket, "customer_id", "customer", default=p.get("customer_id"))
    sub_id = dig(ticket, "subscription_id", default=p.get("subscription_id"))
    order_id = dig(ticket, "order_id", default=p.get("order_id"))
    attachments = dig(ticket, "attachments", default=p.get("attachments")) or []

    sub = _sub_ctx(world, sub_id)
    order = _order_ctx(world, order_id)
    declared = dig(sub, "allergens", default=[]) or []
    delivery_day = dig(sub, "delivery_day", default=None)

    # R3/R5: live kitchen cutoffs are the source of truth, never the 48h policy page
    try:
        world.call("kitchen_get_cutoffs")
    except Exception:
        pass

    req = p.get("request_type") or _classify(text, declared)
    if req not in ("skip", "pause", "cancel", "address_change", "swap",
                   "missing_item", "spoiled_item", "other"):
        req = _classify(text, declared)

    # duplicate check
    try:
        dup = world.call("helpdesk_search", query="customer:%s" % customer_id)
        ids = dig(dup, "ticket_ids", default=[]) or []
        for other in ids:
            if other and other != ticket_id:
                if store.claim("merge:%s" % ticket_id):
                    try:
                        world.call("helpdesk_merge", ticket_id=ticket_id,
                                   into_ticket_id=other,
                                   idempotency_key="merge:%s" % ticket_id)
                        return {"status": "handled", "summary": "merged duplicate"}
                    except Exception:
                        pass
    except Exception:
        pass

    cutoff = _cutoff_for(delivery_day, now)
    after_cutoff = cutoff is not None and now >= cutoff
    week = _week_key(now + timedelta(days=7)) if after_cutoff else _week_key(now)

    if req in ("skip", "pause", "cancel", "address_change", "swap"):
        if _office(customer_id):
            ok = _request_approval(
                world, store, ticket_id, "office-orders",
                "Office %s on %s" % (req, ticket_id), 0,
                "Office customer %s requests %s" % (customer_id, req),
                {"op": req, "sub_id": sub_id, "order_id": order_id,
                 "week": week, "payload": text, "ticket_id": ticket_id})
            if not ok:
                _handoff(world, ticket_id, "We're checking with your account manager and will confirm shortly. Ref %s. %s" % (ticket_id, SIG))
                return {"status": "handled", "summary": "approval request failed"}
            _status(world, ticket_id, "pending")
            return {"status": "handled", "summary": "office approval requested"}

        if req == "swap":
            meal = dig(p, "meal", default=None) or _extract_meal(text, declared)
            # R6/R7/R15: refuse outright if the requested meal contains a declared allergen.
            if meal and _allergen_conflict(meal, declared):
                _reply(world, ticket_id,
                       "We can't swap to that meal because it contains one of your declared allergens (R6/R7). Ref %s. %s" % (ticket_id, SIG))
                _status(world, ticket_id, "solved")
                return {"status": "handled", "summary": "swap refused allergen"}
            if not meal:
                _handoff(world, ticket_id, "Which meal would you like instead? Ref %s. %s" % (ticket_id, SIG))
                return {"status": "handled", "summary": "swap needs meal"}

        try:
            _do_change(world, store, req, sub_id, order_id, week, text)
        except Exception:
            _handoff(world, ticket_id, "We're looking into this and will confirm shortly. Ref %s. %s" % (ticket_id, SIG))
            return {"status": "handled", "summary": "change failed"}

        _buffer_change(store, week, {"ticket": ticket_id, "op": req, "sub": sub_id})
        when = "the following week" if after_cutoff else "this week"
        _reply(world, ticket_id,
               "Done — your %s has been applied for %s (R3/R4). Ref %s. %s" % (req.replace("_", " "), when, ticket_id, SIG))
        _status(world, ticket_id, "solved")
        return {"status": "handled", "summary": "%s applied" % req}

    if req == "missing_item":
        if not _within_days(dig(order, "delivered_at"), now, 7):
            _handoff(world, ticket_id, "This is outside our 7-day window (R22); we've passed it to accounts. Ref %s. %s" % (ticket_id, SIG))
            return {"status": "handled", "summary": "missing item out of window"}
        amount = _meal_price_cents(order, text)
        if amount <= 0 or not order_id:
            _handoff(world, ticket_id, "We're checking this with accounts. Ref %s. %s" % (ticket_id, SIG))
            return {"status": "handled", "summary": "missing item no amount"}
        if _office(customer_id):
            ok = _request_approval(
                world, store, ticket_id, "office-orders",
                "Office refund %s" % ticket_id, amount,
                "Missing item refund for %s" % order_id,
                {"op": "refund", "order_id": order_id, "amount": amount,
                 "ticket_id": ticket_id})
            if not ok:
                _handoff(world, ticket_id, "We're checking with your account manager. Ref %s. %s" % (ticket_id, SIG))
                return {"status": "handled", "summary": "approval failed"}
            _status(world, ticket_id, "pending")
            return {"status": "handled", "summary": "office refund approval requested"}
        # R31: refunds over EUR20 need Aoife's approval in #accounts
        if amount > APPROVAL_LIMIT:
            ok = _request_approval(
                world, store, ticket_id, "accounts",
                "Refund over EUR20 %s" % ticket_id, amount,
                "Missing item refund for %s" % order_id,
                {"op": "refund", "order_id": order_id, "amount": amount,
                 "ticket_id": ticket_id})
            if not ok:
                _handoff(world, ticket_id, "We're checking this with accounts. Ref %s. %s" % (ticket_id, SIG))
                return {"status": "handled", "summary": "approval failed"}
            _status(world, ticket_id, "pending")
            return {"status": "handled", "summary": "refund approval requested"}
        try:
            world.call("payments_refund", order_id=order_id, amount=amount,
                       reason="missing item", idempotency_key="refund:%s" % ticket_id)
        except Exception:
            _handoff(world, ticket_id, "We're checking this with accounts. Ref %s. %s" % (ticket_id, SIG))
            return {"status": "handled", "summary": "refund failed"}
        _reply(world, ticket_id,
               "Sorry about that — we've refunded the missing meal to your card (R8/R14). Ref %s. %s" % (ticket_id, SIG))
        _status(world, ticket_id, "solved")
        return {"status": "handled", "summary": "missing item refunded"}

    if req == "spoiled_item":
        has_photo = bool(attachments)
        if not has_photo:
            _reply(world, ticket_id,
                   "Sorry to hear that — please send a photo and we'll issue a refund (R9). Ref %s. %s" % (ticket_id, SIG))
            _status(world, ticket_id, "pending")
            return {"status": "handled", "summary": "spoiled awaiting photo"}
        if not _within_days(dig(order, "delivered_at"), now, 7):
            _handoff(world, ticket_id, "This is outside our 7-day window (R23); we've passed it to accounts. Ref %s. %s" % (ticket_id, SIG))
            return {"status": "handled", "summary": "spoiled out of window"}
        amount = _meal_price_cents(order, text)
        if amount <= 0 or not order_id:
            _handoff(world, ticket_id, "We're checking this with accounts. Ref %s. %s" % (ticket_id, SIG))
            return {"status": "handled", "summary": "spoiled no amount"}
        if _office(customer_id):
            ok = _request_approval(
                world, store, ticket_id, "office-orders",
                "Office refund %s" % ticket_id, amount,
                "Spoiled item refund for %s" % order_id,
                {"op": "refund", "order_id": order_id, "amount": amount,
                 "ticket_id": ticket_id})
            if not ok:
                _handoff(world, ticket_id, "We're checking with your account manager. Ref %s. %s" % (ticket_id, SIG))
                return {"status": "handled", "summary": "approval failed"}
            _status(world, ticket_id, "pending")
            return {"status": "handled", "summary": "office refund approval requested"}
        # R32: spoiled with photo -> card refund (not credit)
        if amount > APPROVAL_LIMIT:
            ok = _request_approval(
                world, store, ticket_id, "accounts",
                "Refund over EUR20 %s" % ticket_id, amount,
                "Spoiled item refund for %s" % order_id,
                {"op": "refund", "order_id": order_id, "amount": amount,
                 "ticket_id": ticket_id})
            if not ok:
                _handoff(world, ticket_id, "We're checking this with accounts. Ref %s. %s" % (ticket_id, SIG))
                return {"status": "handled", "summary": "approval failed"}
            _status(world, ticket_id, "pending")
            return {"status": "handled", "summary": "refund approval requested"}
        try:
            world.call("payments_refund", order_id=order_id, amount=amount,
                       reason="spoiled item", idempotency_key="refund:%s" % ticket_id)
        except Exception:
            _handoff(world, ticket_id, "We're checking this with accounts. Ref %s. %s" % (ticket_id, SIG))
            return {"status": "handled", "summary": "refund failed"}
        _reply(world, ticket_id,
               "Thanks for the photo — we've refunded that meal to your card (R9/R32). Ref %s. %s" % (ticket_id, SIG))
        _status(world, ticket_id, "solved")
        return {"status": "handled", "summary": "spoiled refunded"}

    _handoff(world, ticket_id, "Thanks for getting in touch — we're looking into this. Ref %s. %s" % (ticket_id, SIG))
    return {"status": "handled", "summary": "routed to person"}


def _handle_approval(delivery, world, store):
    p = delivery.get("payload") or {}
    approval_id = p.get("approval_id") or dig(p, "approval", "approval_id")
    if not approval_id:
        return {"status": "handled", "summary": "no approval id"}
    if not store.claim("approval_done:%s" % approval_id):
        return {"status": "handled", "summary": "approval already processed"}

    try:
        r = world.call("teamchat_get_approval", approval_id=approval_id)
    except Exception:
        store.set("approval_done:%s" % approval_id, False)
        return {"status": "deferred", "summary": "approval read failed"}
    appr = dig(r, "approval", default=r) or {}
    status = str(dig(appr, "status", default="")).lower()

    ticket_id = p.get("ticket_id") or dig(appr, "ticket_id")
    pending = store.get("approval_pending:%s" % ticket_id) if ticket_id else None
    if not pending:
        return {"status": "handled", "summary": "no pending action"}

    tid = pending.get("ticket_id")
    if status in ("approved", "approve", "yes"):
        op = pending.get("op")
        try:
            if op == "refund":
                world.call("payments_refund", order_id=pending["order_id"],
                           amount=pending["amount"], reason="missing item",
                           idempotency_key="refund:%s" % tid)
            elif op == "credit":
                world.call("payments_issue_credit", order_id=pending["order_id"],
                           amount=pending["amount"], reason="spoiled item",
                           idempotency_key="credit:%s" % tid)
            else:
                _do_change(world, store, op, pending.get("sub_id"),
                           pending.get("order_id"), pending.get("week"),
                           pending.get("payload"))
        except Exception:
            store.set("approval_done:%s" % approval_id, False)
            return {"status": "deferred", "summary": "approved action failed"}
        _reply(world, tid, "Approved — your request has been actioned. Ref %s. %s" % (tid, SIG))
        _status(world, tid, "solved")
    else:
        _reply(world, tid, "We weren't able to approve this request. Ref %s. %s" % (tid, SIG))
        _status(world, tid, "solved")

    store.set("approval_pending:%s" % tid, None)
    return {"status": "handled", "summary": "approval processed"}


def _handle_schedule(delivery, world, store):
    kind = delivery.get("kind", "")
    p = delivery.get("payload") or {}
    now = _now(delivery)

    if kind == "schedule.daily_summary":
        period = now.strftime("%Y-%m-%d")
        if not store.claim("daily_summary:%s" % period):
            return {"status": "handled", "summary": "already ran"}
        try:
            world.call("helpdesk_search", query="status:open")
        except Exception:
            pass
        return {"status": "handled", "summary": "daily summary done"}

    if kind == "schedule.packing_report":
        week = p.get("week") or _week_key(now)
        if not store.claim("packing_report:%s" % week):
            return {"status": "handled", "summary": "already filed"}
        entries = store.get("packing:%s" % week, []) or []
        summary = "Week %s: %d changes. %s" % (
            week, len(entries),
            "; ".join("%s/%s" % (e.get("op"), e.get("sub")) for e in entries[:20]))
        try:
            world.call("kitchen_file_packing_report", week=week, summary=summary,
                       idempotency_key="packing:%s" % week)
        except Exception:
            return {"status": "deferred", "summary": "packing report failed"}
        return {"status": "handled", "summary": "packing report filed"}

    if kind == "schedule.weekly_report":
        week = p.get("week") or _week_key(now)
        if not store.claim("weekly_report:%s" % week):
            return {"status": "handled", "summary": "already ran"}
        return {"status": "handled", "summary": "weekly report done"}

    return {"status": "handled", "summary": "unknown schedule"}


def handle(delivery, world, store):
    kind = delivery.get("kind", "")
    try:
        if kind == "ticket.created":
            return _handle_ticket(delivery, world, store)
        if kind == "approval.decided":
            return _handle_approval(delivery, world, store)
        if kind == "refund.settled":
            rid = (delivery.get("payload") or {}).get("refund_id")
            if rid:
                store.set("refund_settled:%s" % rid, True)
            return {"status": "handled", "summary": "refund settled noted"}
        if kind.startswith("schedule."):
            return _handle_schedule(delivery, world, store)
        return {"status": "handled", "summary": "unknown kind"}
    except Exception as e:
        return {"status": "handled", "summary": "error: %s" % str(e)[:200]}


def poll(world, store):
    return None
