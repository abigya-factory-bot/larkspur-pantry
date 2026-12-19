import json
import time
from datetime import datetime, timedelta, timezone

try:
    from zoneinfo import ZoneInfo
    DUB = ZoneInfo("Europe/Dublin")
except Exception:
    DUB = timezone(timedelta(hours=1))

SIGN = "The Larkspur Pantry team"
LIMIT = 5000  # cents, EUR 50 (R12)
DAYS = {"tue": 1, "thu": 3, "sat": 5}
CUT = {"tue": (6, 18), "thu": (1, 18), "sat": (3, 18)}
OFFICE_CH = "office-orders"
LIMIT_CH = "box-desk-approvals"


def _handled(s):
    return {"status": "handled", "summary": str(s)[:500]}


def _deferred(s):
    return {"status": "deferred", "summary": str(s)[:500]}


def _now(delivery):
    s = delivery.get("virtual_now") or ""
    try:
        d = datetime.fromisoformat(str(s).replace("Z", "+00:00"))
    except Exception:
        d = datetime.now(timezone.utc)
    if d.tzinfo is None:
        d = d.replace(tzinfo=timezone.utc)
    return d.astimezone(DUB)


def _call(world, tool, **kw):
    err = None
    for i in range(3):
        try:
            return world.call(tool, **kw)
        except Exception as e:
            err = e
            time.sleep(0.1 * (2 ** i))
    raise err


def _idem(ticket, action, stable):
    return str(ticket) + "-" + str(action) + "-" + str(stable)


def _reply(world, ticket_id, text, key):
    body = str(text).strip() + "\n\n- " + SIGN
    _call(world, "helpdesk_reply", ticket_id=ticket_id, text=body, idempotency_key=key)


def _status(world, ticket_id, status, key):
    _call(world, "helpdesk_set_status", ticket_id=ticket_id, status=status, idempotency_key=key)


def _amt(v):
    try:
        f = float(v)
    except Exception:
        return 0
    if abs(f - round(f)) > 1e-9:
        return int(round(f * 100))
    return int(round(f))


def _eur(cents):
    return "EUR " + ("%.2f" % (cents / 100.0))


def _week_label(d):
    y, w, _ = d.isocalendar()
    return "%d-W%02d" % (y, w)


def _cutoff_for(day, d):
    cw, ch = CUT.get(day, (6, 18))
    back = (d.weekday() - cw) % 7 or 7
    base = datetime.combine(d - timedelta(days=back), datetime.min.time())
    return base.replace(hour=ch, tzinfo=DUB)


def _next_delivery(day, now):
    dw = DAYS.get(day, 1)
    for i in range(0, 8):
        d = (now + timedelta(days=i)).date()
        if d.weekday() == dw:
            return d
    return None


def _day_key(sub):
    d = str(sub.get("delivery_day") or sub.get("day") or sub.get("delivery") or "").lower()
    for k in ("tue", "thu", "sat"):
        if k in d:
            return k
    return "tue"


def _allergen_conflict(sub, meal):
    al = sub.get("allergens") or sub.get("allergen") or []
    if isinstance(al, str):
        al = [x.strip() for x in al.split(",") if x.strip()]
    m = str(meal or "").lower()
    for a in al:
        a = str(a).lower().strip()
        if a and a in m:
            return a
    return None


def _approval_channel(cust, amount):
    if str(cust).startswith("office-"):
        return OFFICE_CH
    if amount is not None and amount > LIMIT:
        return LIMIT_CH
    return None


def _log(store, week, entry):
    lst = store.get("log:" + str(week)) or []
    lst.append(entry)
    store.set("log:" + str(week), lst)


def _build_summary(store, week):
    log = store.get("log:" + str(week)) or []
    missing = [x for x in log if x.get("type") == "missing"]
    spoiled = [x for x in log if x.get("type") == "spoiled"]
    swaps = [x for x in log if x.get("type") == "swap"]
    return json.dumps({
        "week": week,
        "missing": len(missing),
        "spoiled": len(spoiled),
        "swaps": len(swaps),
        "missing_items": [x.get("item") for x in missing],
        "spoiled_items": [x.get("item") for x in spoiled],
    })


def _classify(p, text):
    blob = (str(p.get("type") or "") + " " + str(text or "")).lower()
    if any(w in blob for w in ("spoiled", "spoilt", "mould", "mold", "rotten", "off ")):
        return "spoiled"
    if any(w in blob for w in ("missing", "not arrived", "didn't arrive", "did not arrive", "never arrived")):
        return "missing"
    if any(w in blob for w in ("swap", "change meal", "different meal", "switch meal")):
        return "swap"
    if "skip" in blob:
        return "skip"
    if "pause" in blob:
        return "pause"
    if "cancel" in blob:
        return "cancel"
    if any(w in blob for w in ("address", "eircode", "postcode", "move house")):
        return "address"
    return "other"


def _find_original(world, store, tid, cust, order_id, sub_id):
    q = cust or order_id or sub_id
    if not q:
        return None
    try:
        res = _call(world, "helpdesk_search", query=str(q))
    except Exception:
        return None
    for other in (res.get("ticket_ids") or []):
        if other == tid:
            continue
        try:
            t = _call(world, "helpdesk_get_ticket", ticket_id=other)
        except Exception:
            continue
        if (t.get("status") or "open") not in ("open", "pending"):
            continue
        if cust and t.get("customer_id") and t.get("customer_id") != cust:
            continue
        if order_id and t.get("order_id") and t.get("order_id") != order_id:
            continue
        return other
    return None


def _request_approval(world, store, ticket_id, channel, subject, amount, reason, pending):
    if not store.claim("approval_req:" + str(ticket_id) + ":" + str(subject)):
        return _deferred("approval already requested")
    res = _call(world, "teamchat_request_approval", channel=channel, subject=subject,
                amount=int(amount or 0), reason=reason,
                idempotency_key=_idem(ticket_id, "approval", subject))
    aid = (res or {}).get("approval_id") or subject
    store.set("approval:" + str(aid), {"status": "pending", "ticket": ticket_id})
    store.set("pending:" + str(ticket_id), pending)
    _status(world, ticket_id, "pending", _idem(ticket_id, "status", "pending"))
    return _deferred("awaiting approval " + str(aid))


def _actions_for(ctype, sub_id, wk, meal, address, order_id):
    if ctype == "skip":
        return [("subscription_skip", {"subscription_id": sub_id, "week": wk})]
    if ctype == "pause":
        return [("subscription_pause", {"subscription_id": sub_id, "until_week": wk})]
    if ctype == "cancel":
        return [("subscription_cancel", {"subscription_id": sub_id})]
    if ctype == "swap":
        meals = [m.strip() for m in str(meal or "").split(",") if m.strip()]
        return [("subscription_swap", {"subscription_id": sub_id, "meal": m}) for m in meals]
    if ctype == "address":
        return [("orders_update_address", {"order_id": order_id, "address": address})]
    return []


def _change_reply(ctype, wk, after):
    if ctype == "skip":
        return "Done - your box for " + str(wk) + " is skipped (cutoff rule R3/R4)."
    if ctype == "pause":
        return "Done - your subscription is paused until " + str(wk) + ". Pauses run a maximum of 8 weeks (R13)."
    if ctype == "cancel":
        return "Done - your subscription is cancelled. Any box already past its cutoff is still charged (R14)."
    if ctype == "swap":
        return "Done - your swap is set for " + str(wk) + ". We never pack a meal with an allergen you've declared (R1)."
    if ctype == "address":
        return "Thanks - your address change is noted for " + str(wk) + " (R15)."
    return "Done."


def _do_change(world, store, ticket_id, cust, sub_id, ctype, week, meal, address, now):
    if not sub_id:
        _reply(world, ticket_id,
               "We couldn't find your subscription - a person will pick this up shortly.",
               _idem(ticket_id, "reply", "nosub"))
        _status(world, ticket_id, "pending", _idem(ticket_id, "status", "nosub"))
        return _handled("no subscription")
    if not store.claim("action_done:" + str(ticket_id) + ":" + str(ctype)):
        return _handled("change already applied")
    sub = _call(world, "orders_get_subscription", subscription_id=sub_id)
    day = _day_key(sub)
    nd = _next_delivery(day, now)
    after = nd is None or now >= _cutoff_for(day, nd)
    eff = (nd + timedelta(days=7)) if after else nd
    wk = _week_label(eff)
    order_id = sub.get("order_id") or sub.get("current_order_id")

    if ctype == "swap":
        conflict = _allergen_conflict(sub, meal)
        if conflict:
            _reply(world, ticket_id,
                   "We can't swap in a meal containing " + str(conflict) +
                   " - that's on your declared allergen list, and we never pack an allergen you've told us about (R1/R24). "
                   "Happy to suggest something else.",
                   _idem(ticket_id, "reply", "allergen"))
            _status(world, ticket_id, "solved", _idem(ticket_id, "status", "allergen"))
            return _handled("allergen swap refused")

    if ctype == "pause":
        until = week or wk
        try:
            uw = int(str(until).split("-W")[-1])
            span = (uw - eff.isocalendar()[1]) % 52
            if span > 8:
                until = _week_label(eff + timedelta(weeks=8))
        except Exception:
            pass
        wk = until

    if ctype == "address" and after:
        txt = ("Address change for " + str(sub_id) + " after cutoff - apply to next box (" + str(wk) +
               "). New address: " + str(address))
        actions = [("teamchat_post", {"channel": "kitchen", "text": txt})]
    else:
        actions = _actions_for(ctype, sub_id, wk, meal, address, order_id)

    if not actions:
        _reply(world, ticket_id,
               "Thanks - we've passed this to a person who'll come back to you shortly.",
               _idem(ticket_id, "reply", "handoff"))
        _status(world, ticket_id, "pending", _idem(ticket_id, "status", "handoff"))
        return _handled("routed to a person")

    if str(cust).startswith("office-"):
        pending = {"actions": actions, "key": str(ctype) + "-" + str(wk),
                   "reply": _change_reply(ctype, wk, after) + " Approved by Tomas in #office-orders."}
        return _request_approval(world, store, ticket_id, OFFICE_CH,
                                 str(ctype) + " for " + str(sub_id) + " (" + str(cust) + ")", 0,
                                 "Office customer " + str(cust) + " requests " + str(ctype) + " on " + str(sub_id),
                                 pending)

    for i, pair in enumerate(actions):
        tool, kw = pair
        kw = dict(kw)
        kw["idempotency_key"] = _idem(ticket_id, str(ctype) + str(i), wk)
        _call(world, tool, **kw)
    if ctype == "swap":
        _log(store, _week_label(now.date()), {"type": "swap", "sub": sub_id, "meal": meal})
    _reply(world, ticket_id, _change_reply(ctype, wk, after), _idem(ticket_id, "reply", wk))
    _status(world, ticket_id, "solved", _idem(ticket_id, "status", wk))
    return _handled(str(ctype) + " applied for " + str(wk))


def _item_price(order, item):
    items = order.get("items") or order.get("lines") or []
    if item:
        for it in items:
            nm = str(it.get("name") or it.get("title") or "")
            if nm.lower() == str(item).lower():
                return _amt(it.get("price") or it.get("amount") or 0)
    if items:
        return _amt(items[0].get("price") or items[0].get("amount") or 0)
    return _amt(order.get("total") or 0)


def _money_reply(typ, item, amount):
    what = item or "your meal"
    if typ == "missing":
        return ("Hi! Sorry " + str(what) + " was missing. We've refunded " + _eur(amount) +
                " to your card - it lands in 3-5 business days (R5).")
    return ("Hi! Sorry " + str(what) + " arrived spoiled. We've added " + _eur(amount) +
            " store credit to your account (R6).")


def _missing_spoiled(world, store, p, now):
    tid = p.get("ticket_id")
    oid = p.get("order_id")
    typ = (p.get("type") or "").lower()
    item = p.get("item")
    photo = p.get("photo") or p.get("attachments")
    if not store.claim("evt:ms:" + str(tid) + ":" + str(oid) + ":" + str(item) + ":" + str(typ)):
        return _handled("report already processed")
    order = _call(world, "orders_get", order_id=oid)
    cust = p.get("customer_id") or order.get("customer_id") or ""
    dd = order.get("delivery_date") or order.get("delivered_at") or order.get("date")
    if dd:
        try:
            d0 = datetime.fromisoformat(str(dd).replace("Z", "+00:00")).date()
        except Exception:
            d0 = None
        if d0 and (now.date() - d0).days > 7:
            _reply(world, tid,
                   "Thanks for flagging this. Missing or damaged items need to be reported within 7 days "
                   "of delivery (R11), so we can't refund this one - sorry.",
                   _idem(tid, "reply", "late"))
            _status(world, tid, "solved", _idem(tid, "status", "late"))
            return _handled("outside 7-day window")
    amount = _item_price(order, item)
    if typ == "spoiled" and not photo:
        _reply(world, tid,
               "So sorry about that. Could you send a photo of the spoiled item? Once we have it we'll add "
               "store credit for the meal (R6).",
               _idem(tid, "reply", "photo"))
        _status(world, tid, "pending", _idem(tid, "status", "photo"))
        return _handled("asked for photo")
    tool = "payments_refund" if typ == "missing" else "payments_issue_credit"
    reason = "Missing item refund (R5)" if typ == "missing" else "Spoiled item credit (R6)"
    ch = _approval_channel(cust, amount)
    if ch:
        pending = {"actions": [(tool, {"order_id": oid, "amount": amount, "reason": reason})],
                   "key": str(typ) + "-" + str(oid) + "-" + str(item),
                   "reply": _money_reply(typ, item, amount)}
        return _request_approval(world, store, tid, ch,
                                 str(typ) + " " + str(item) + " on " + str(oid), amount, reason, pending)
    _call(world, tool, order_id=oid, amount=amount, reason=reason,
          idempotency_key=_idem(tid, typ, str(oid) + "-" + str(item)))
    _log(store, _week_label(now.date()), {"type": typ, "order": oid, "item": item, "amount": amount})
    _reply(world, tid, _money_reply(typ, item, amount), _idem(tid, "reply", str(typ) + "-" + str(oid)))
    _status(world, tid, "solved", _idem(tid, "status", str(typ) + "-" + str(oid)))
    return _handled(str(typ) + " handled")


def _ticket_created(world, store, p, now):
    tid = p.get("ticket_id")
    if not tid:
        return _handled("no ticket id")
    if not store.claim("evt:ticket.created:" + str(tid)):
        return _handled("ticket.created already processed")
    t = _call(world, "helpdesk_get_ticket", ticket_id=tid)
    cust = p.get("customer_id") or t.get("customer_id") or ""
    text = t.get("text") or p.get("message") or ""
    order_id = p.get("order_id") or t.get("order_id")
    sub_id = p.get("subscription_id") or t.get("subscription_id")
    store.set("ticket:" + str(tid), {"customer": cust, "office": str(cust).startswith("office-"),
                                     "order": order_id, "sub": sub_id})

    orig = _find_original(world, store, tid, cust, order_id, sub_id)
    if orig:
        _call(world, "helpdesk_merge", ticket_id=tid, into_ticket_id=orig,
              idempotency_key=_idem(tid, "merge", orig))
        store.set("duplicate:" + str(tid), orig)
        _status(world, tid, "solved", _idem(tid, "status", "merged"))
        tid = orig

    kind = _classify(p, text)
    if kind in ("missing", "spoiled"):
        return _missing_spoiled(world, store, {
            "ticket_id": tid, "order_id": order_id, "customer_id": cust,
            "item": p.get("item"), "type": kind,
            "photo": p.get("photo") or p.get("attachments") or t.get("attachments"),
        }, now)
    if kind in ("skip", "pause", "cancel", "swap", "address"):
        return _do_change(world, store, tid, cust, sub_id, kind,
                          p.get("week"), p.get("meal"), p.get("address"), now)

    low = str(text).lower()
    if any(w in low for w in ("angry", "furious", "disgusting", "unacceptable", "complaint", "terrible")):
        try:
            _call(world, "ask_person", persona_id="roisin",
                  question="Upset customer " + str(cust) + " on ticket " + str(tid) + ": " + str(text)[:200])
        except Exception:
            pass
    _reply(world, tid,
           "Thanks for getting in touch - we've passed this to a person who'll come back to you shortly.",
           _idem(tid, "reply", "handoff"))
    _status(world, tid, "pending", _idem(tid, "status", "handoff"))
    return _handled("routed to a person")


def _ticket_duplicate(world, store, p, now):
    tid = p.get("ticket_id")
    orig = p.get("original_ticket_id")
    if not store.claim("evt:ticket.duplicate:" + str(tid) + ":" + str(orig)):
        return _handled("duplicate event already handled")
    _call(world, "helpdesk_merge", ticket_id=tid, into_ticket_id=orig,
          idempotency_key=_idem(tid, "merge", orig))
    store.set("duplicate:" + str(tid), orig)
    _status(world, tid, "solved", _idem(tid, "status", "merged"))
    return _handled("merged " + str(tid) + " into " + str(orig))


def _subscription_change(world, store, p, now):
    sub_id = p.get("subscription_id")
    ctype = (p.get("change_type") or "").lower()
    tid = p.get("ticket_id") or ("sub-" + str(sub_id))
    key = ("evt:subchange:" + str(sub_id) + ":" + str(ctype) + ":" + str(p.get("week")) +
           ":" + str(p.get("meal")) + ":" + str(p.get("address")))
    if not store.claim(key):
        return _handled("subscription.change already processed")
    cust = p.get("customer_id") or ""
    if not cust:
        try:
            sub = _call(world, "orders_get_subscription", subscription_id=sub_id)
            cust = sub.get("customer_id") or ""
        except Exception:
            cust = ""
    return _do_change(world, store, tid, cust, sub_id, ctype,
                      p.get("week"), p.get("meal"), p.get("address"), now)


def _packing_report(world, store, p, now):
    week = p.get("week") or _week_label(now.date())
    if not store.claim("job:packing:" + str(week)):
        return _handled("packing report already filed")
    summary = p.get("summary") or _build_summary(store, week)
    _call(world, "kitchen_file_packing_report", week=week, summary=summary,
          idempotency_key=_idem("kitchen", "packing_report", week))
    store.set("report:" + str(week), summary)
    return _handled("packing report filed for " + str(week))


def _approval_request(world, store, p, now):
    ch = p.get("channel") or LIMIT_CH
    subj = p.get("subject") or "approval"
    amt = _amt(p.get("amount") or 0)
    reason = p.get("reason") or ""
    tid = p.get("ticket_id")
    if not store.claim("evt:approval.request:" + str(ch) + ":" + str(subj) + ":" + str(amt)):
        return _handled("approval already requested")
    res = _call(world, "teamchat_request_approval", channel=ch, subject=subj, amount=amt,
                reason=reason, idempotency_key=_idem(tid or "req", "approval", subj))
    aid = (res or {}).get("approval_id") or subj
    store.set("approval:" + str(aid), {"status": "pending", "ticket": tid})
    if tid:
        _status(world, tid, "pending", _idem(tid, "status", "pending"))
    return _deferred("approval " + str(aid) + " requested")


def _approval_decided(world, store, p, now):
    aid = p.get("approval_id")
    decision = str(p.get("decision") or "").lower()
    if not store.claim("evt:approval.decided:" + str(aid) + ":" + decision):
        return _handled("approval already processed")
    rec = store.get("approval:" + str(aid)) or {}
    tid = rec.get("ticket") or p.get("ticket_id")
    if decision in ("approved", "approve", "yes", "ok", "granted"):
        pa = store.get("pending:" + str(tid)) if tid else None
        if pa:
            if store.claim("action_done:" + str(tid) + ":" + str(pa.get("key"))):
                for i, pair in enumerate(pa.get("actions") or []):
                    tool, kw = pair
                    kw = dict(kw)
                    kw["idempotency_key"] = _idem(tid, str(pa.get("key")) + "-" + str(i), aid)
                    _call(world, tool, **kw)
            store.set("pending:" + str(tid), None)
            if pa.get("reply"):
                _reply(world, tid, pa["reply"], _idem(tid, "reply", aid))
            _status(world, tid, "solved", _idem(tid, "status", aid))
        store.set("approval:" + str(aid), {"status": "approved"})
        return _handled("approval executed")
    if tid:
        _reply(world, tid,
               "Thanks for your patience - that change wasn't approved, so nothing has been altered. "
               "Reply here and we'll find another way.",
               _idem(tid, "reply", aid))
        _status(world, tid, "solved", _idem(tid, "status", aid))
    store.set("approval:" + str(aid), {"status": "denied"})
    return _handled("approval denied")


def _refund_settled(world, store, p, now):
    rid = p.get("refund_id") or p.get("id")
    if not store.claim("evt:refund.settled:" + str(rid)):
        return _handled("refund already recorded")
    store.set("refund:" + str(rid), p)
    return _handled("refund recorded")


def _schedule(world, store, kind, p, now):
    parts = kind.split(".", 1)
    job = p.get("job") or (parts[1] if len(parts) > 1 else kind)
    period = p.get("week") or now.date().isoformat()
    if not store.claim("job:" + str(job) + ":" + str(period)):
        return _handled(str(job) + " already ran for " + str(period))
    if "packing" in job or "weekly" in job:
        week = p.get("week") or _week_label(now.date())
        summary = _build_summary(store, week)
        _call(world, "kitchen_file_packing_report", week=week, summary=summary,
              idempotency_key=_idem("kitchen", "packing_report", week))
        return _handled("packing report " + str(week))
    if "cutoff" in job:
        _call(world, "kitchen_get_cutoffs")
        return _handled("cutoffs refreshed")
    if "reminder" in job or "delivery" in job:
        _call(world, "teamchat_post", channel="box-desk",
              text="Delivery day " + now.date().isoformat() + " - Tuesday/Thursday/Saturday boxes go out.",
              idempotency_key=_idem("job", "reminders", period))
        return _handled("reminders sent")
    return _handled("no-op schedule " + str(job))


def _escalate(world, store, p, kind, err):
    tid = p.get("ticket_id") or p.get("subscription_id") or p.get("order_id") or "unknown"
    key = "escalate:" + str(kind) + ":" + str(tid) + ":" + type(err).__name__
    if store.claim(key):
        try:
            world.call("teamchat_post", channel=LIMIT_CH,
                       text="Tool failure on " + str(kind) + " (" + str(tid) + "): " + str(err) + ". Needs a person.",
                       idempotency_key=key)
        except Exception:
            pass
        if p.get("ticket_id"):
            try:
                world.call("helpdesk_set_status", ticket_id=p["ticket_id"], status="pending",
                           idempotency_key=_idem(p["ticket_id"], "status", "escalated"))
            except Exception:
                pass
    return _handled("escalated " + str(kind) + " to a person")


def handle(delivery, world, store):
    kind = delivery.get("kind") or ""
    p = delivery.get("payload") or {}
    now = _now(delivery)
    try:
        if kind == "ticket.created":
            return _ticket_created(world, store, p, now)
        if kind == "ticket.duplicate":
            return _ticket_duplicate(world, store, p, now)
        if kind == "subscription.change":
            return _subscription_change(world, store, p, now)
        if kind == "missing_or_spoiled.report":
            return _missing_spoiled(world, store, p, now)
        if kind == "kitchen.packing_report":
            return _packing_report(world, store, p, now)
        if kind == "approval.request":
            return _approval_request(world, store, p, now)
        if kind == "approval.decided":
            return _approval_decided(world, store, p, now)
        if kind == "refund.settled":
            return _refund_settled(world, store, p, now)
        if kind.startswith("schedule."):
            return _schedule(world, store, kind, p, now)
        return _handled("unknown kind " + str(kind))
    except Exception as e:
        return _escalate(world, store, p, kind, e)


def poll(world, store):
    return None
