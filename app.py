import json
import time
from datetime import datetime, timedelta, timezone

try:
    from zoneinfo import ZoneInfo
    DUB = ZoneInfo("Europe/Dublin")
except Exception:
    DUB = timezone(timedelta(hours=1))

SIGN = "The Larkspur Pantry team"
LIMIT = 5000  # cents, €50 (R12)
DAYS = {"tue": 1, "thu": 3, "sat": 5}
CUT = {"tue": (6, 18), "thu": (1, 18), "sat": (3, 18)}
OFFICE_CH = "office-orders"
LIMIT_CH = "box-desk-approvals"
KITCHEN_CH = "kitchen"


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
    return f"{ticket}-{action}-{stable}"


def _reply(world, ticket_id, text, key):
    _call(world, "helpdesk_reply", ticket_id=ticket_id,
          text=text.strip() + "\n\n— " + SIGN, idempotency_key=key)


def _status(world, ticket_id, status, key):
    _call(world, "helpdesk_set_status", ticket_id=ticket_id, status=status,
          idempotency_key=key)


def _norm(s):
    return str(s or "").lower().strip()


def _num(v):
    if isinstance(v, bool):
        return None
    if isinstance(v, (int, float)):
        return float(v)
    if isinstance(v, str):
        s = v.strip().replace("€", "").replace(",", "").replace(" ", "")
        try:
            return float(s)
        except Exception:
            return None
    return None


def _amt(v):
    f = _num(v)
    if f is None:
        return 0
    if abs(f - round(f)) > 1e-9:
        return int(round(f * 100))
    n = int(round(f))
    if 0 < n < 100:
        return n * 100
    return n


def _eur(cents):
    return f"€{cents / 100:.2f}"


def _week_label(d):
    y, w, _ = d.isocalendar()
    return f"{y}-W{w:02d}"


def _cutoff_for(day, d):
    cw, ch = CUT.get(day, (6, 18))
    back = (d.weekday() - cw) % 7
    return datetime.combine(d - timedelta(days=back), datetime.min.time()).replace(hour=ch, tzinfo=DUB)


def _next_delivery(day, now):
    dw = DAYS.get(day, 1)
    for i in range(0, 8):
        d = (now + timedelta(days=i)).date()
        if d.weekday() == dw:
            return d
    return None


def _resolve_week(day, now, requested):
    dw = DAYS.get(day, 1)
    base = None
    if requested:
        try:
            y, w = str(requested).upper().split("-W")
            base = datetime.fromisocalendar(int(y), int(w), dw + 1).date()
        except Exception:
            base = None
    if base is None or base < now.date():
        base = _next_delivery(day, now)
    if base is None:
        return None, False
    cutoff = _cutoff_for(day, base)
    after = now >= cutoff
    eff = base + timedelta(days=7) if after else base
    return eff, after


def _day_key(sub):
    d = _norm(sub.get("delivery_day") or sub.get("day") or sub.get("delivery") or "")
    for k in ("tue", "thu", "sat"):
        if k in d:
            return k
    return "tue"


def _variants(a):
    a = _norm(a)
    out = set()
    if not a:
        return out
    out.add(a)
    out.add(a[:-1] if a.endswith("s") else a + "s")
    for w in a.replace(",", " ").replace("/", " ").split():
        if len(w) > 2:
            out.add(w)
            out.add(w[:-1] if w.endswith("s") else w + "s")
    return {x for x in out if len(x) > 2}


def _allergens(sub):
    al = None
    for f in ("allergens", "allergen", "declared_allergens", "allergies", "allergy", "dietary_allergens"):
        if sub.get(f):
            al = sub[f]
            break
    if al is None:
        return []
    if isinstance(al, str):
        al = [x.strip() for x in al.replace(";", ",").split(",") if x.strip()]
    out = []
    for a in al:
        if isinstance(a, dict):
            a = a.get("name") or a.get("allergen") or ""
        s = _norm(a)
        if s:
            out.append(s)
    return out


def _meal_allergens(sub, meal):
    meals = sub.get("meals") or sub.get("menu") or sub.get("available_meals") or []
    if not isinstance(meals, list):
        return []
    target = _norm(meal)
    for m in meals:
        if not isinstance(m, dict):
            continue
        name = _norm(m.get("name") or m.get("title") or m.get("meal") or "")
        mid = _norm(m.get("id") or m.get("meal_id") or "")
        if not name and not mid:
            continue
        if target and (target == name or target == mid or (name and (target in name or name in target))):
            al = m.get("allergens") or m.get("allergen") or m.get("contains") or []
            if isinstance(al, str):
                al = [x.strip() for x in al.replace(";", ",").split(",") if x.strip()]
            return [_norm(a) for a in al if _norm(a)]
    return []


def _allergen_conflict(sub, meal):
    m = _norm(meal)
    declared = _allergens(sub)
    if not declared:
        return None
    for a in declared:
        for v in _variants(a):
            if v and v in m:
                return a
    for a in _meal_allergens(sub, meal):
        for d in declared:
            if a == d or a in d or d in a:
                return d
    return None


def _approval_channel(cust, amount):
    if str(cust).startswith("office-"):
        return OFFICE_CH
    if amount is not None and amount > LIMIT:
        return LIMIT_CH
    return None


def _log(store, week, entry):
    lst = store.get(f"log:{week}") or []
    lst.append(entry)
    store.set(f"log:{week}", lst)


def _build_summary(store, week):
    log = store.get(f"log:{week}") or []
    missing = [x for x in log if x.get("type") == "missing"]
    spoiled = [x for x in log if x.get("type") == "spoiled"]
    swaps = [x for x in log if x.get("type") == "swap"]
    return json.dumps({
        "week": week,
        "missing": len(missing), "spoiled": len(spoiled), "swaps": len(swaps),
        "missing_items": [x.get("item") for x in missing],
        "spoiled_items": [x.get("item") for x in spoiled],
    })


def _classify(p, text):
    t = _norm(p.get("type"))
    blob = (t + " " + str(text or "")).lower()
    if any(w in blob for w in ("spoiled", "spoilt", "mould", "mold", "rotten", "off ")):
        return "spoiled"
    if any(w in blob for w in ("missing", "not arrived", "didn't arrive", "did not arrive", "never arrived")):
        return "missing"
    if any(w in blob for w in ("address", "eircode", "postcode", "move house", "new address")):
        return "address"
    if any(w in blob for w in ("swap", "switch meal", "different meal", "change meal")):
        return "swap"
    if "skip" in blob:
        return "skip"
    if "pause" in blob:
        return "pause"
    if "cancel" in blob:
        return "cancel"
    return "other"


def _photo_of(*srcs):
    for s in srcs:
        if not isinstance(s, dict):
            continue
        for f in ("photo", "photo_url", "attachments", "attachment", "has_photo", "images"):
            v = s.get(f)
            if v:
                return v
    return None


def _find_original(world, store, tid, cust, order_id, sub_id):
    queries = [q for q in (cust, order_id, sub_id) if q]
    if not queries:
        return None
    seen, cands = set(), []
    for q in queries:
        try:
            res = _call(world, "helpdesk_search", query=str(q))
        except Exception:
            continue
        for other in (res.get("ticket_ids") or []):
            if other != tid and other not in seen:
                seen.add(other)
                cands.append(other)
    fallback = None
    for other in cands:
        try:
            t = _call(world, "helpdesk_get_ticket", ticket_id=other)
        except Exception:
            continue
        if cust and t.get("customer_id") and t.get("customer_id") != cust:
            continue
        if order_id and t.get("order_id") and t.get("order_id") != order_id:
            continue
        if sub_id and t.get("subscription_id") and t.get("subscription_id") != sub_id:
            continue
        if not (cust or order_id or sub_id):
            continue
        if (t.get("status") or "open") in ("open", "pending"):
            return other
        if fallback is None:
            fallback = other
    return fallback


def _request_approval(world, store, ticket_id, channel, subject, amount, reason, pending):
    if not store.claim(f"approval_req:{ticket_id}:{subject}"):
        return _deferred("approval already requested")
    res = _call(world, "teamchat_request_approval", channel=channel, subject=subject,
                amount=int(amount or 0), reason=reason,
                idempotency_key=_idem(ticket_id, "approval", subject))
    aid = (res or {}).get("approval_id") or subject
    store.set(f"approval:{aid}", {"status": "pending", "ticket": ticket_id})
    store.set(f"pending:{ticket_id}", pending)
    _status(world, ticket_id, "pending", _idem(ticket_id, "status", "pending"))
    return _deferred(f"awaiting approval {aid}")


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
    tail = " That's the following week, as your box had already closed (R3/R4)." if after else ""
    if ctype == "skip":
        return f"Done — your box for {wk} is skipped.{tail}"
    if ctype == "pause":
        return f"Done — your subscription is paused until {wk}. Pauses run a maximum of 8 weeks (R13).{tail}"
    if ctype == "cancel":
        return "Done — your subscription is cancelled. Any box already past its cutoff is still charged (R14)."
    if ctype == "swap":
        return f"Done — your swap is set for {wk}. We never pack a meal with an allergen you've declared (R1).{tail}"
    if ctype == "address":
        return f"Thanks — your address change is noted for {wk} (R15).{tail}"
    return "Done."


def _do_change(world, store, ticket_id, cust, sub_id, ctype, week, meal, address, now):
    if not sub_id:
        _reply(world, ticket_id, "We couldn't find your subscription — a person will pick this up shortly.",
               _idem(ticket_id, "reply", "nosub"))
        _status(world, ticket_id, "pending", _idem(ticket_id, "status", "nosub"))
        return _handled("no subscription")
    sub = _call(world, "orders_get_subscription", subscription_id=sub_id)

    if ctype == "swap":
        meals = [m.strip() for m in str(meal or "").split(",") if m.strip()]
        for mm in meals:
            conflict = _allergen_conflict(sub, mm)
            if conflict:
                if store.claim(f"allergen_refused:{ticket_id}:{mm}"):
                    _reply(world, ticket_id,
                           f"Sorry — we can't swap in a meal containing {conflict}. That's on your declared "
                           f"allergen list, and we never pack a meal with an allergen you've told us about "
                           f"(R1/R24). Happy to suggest something else.",
                           _idem(ticket_id, "reply", "allergen"))
                    _status(world, ticket_id, "solved", _idem(ticket_id, "status", "allergen"))
                return _handled("allergen swap refused")

    if not store.claim(f"action_done:{ticket_id}:{ctype}"):
        return _handled("change already applied")

    day = _day_key(sub)
    eff, after = _resolve_week(day, now, week)
    if eff is None:
        eff = now.date()
    wk = _week_label(eff)
    order_id = sub.get("order_id") or sub.get("current_order_id") or sub.get("next_order_id")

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

    if ctype == "address":
        if after:
            actions = [("teamchat_post", {"channel": KITCHEN_CH,
                        "text": f"Address change for {sub_id} after cutoff — apply to next box ({wk}). "
                                f"New address: {address}"})]
        elif order_id:
            actions = [("orders_update_address", {"order_id": order_id, "address": address})]
        else:
            actions = [("teamchat_post", {"channel": KITCHEN_CH,
                        "text": f"Address change for {sub_id} ({wk}): {address}"})]
    else:
        actions = _actions_for(ctype, sub_id, wk, meal, address, order_id)

    if not actions:
        _reply(world, ticket_id, "Thanks — we've passed this to a person who'll come back to you shortly.",
               _idem(ticket_id, "reply", "handoff"))
        _status(world, ticket_id, "pending", _idem(ticket_id, "status", "handoff"))
        return _handled("routed to a person")

    if str(cust).startswith("office-"):
        pending = {"actions": actions, "key": f"{ctype}-{wk}",
                   "reply": _change_reply(ctype, wk, after)}
        return _request_approval(world, store, ticket_id, OFFICE_CH,
                                 f"{ctype} for {sub_id} ({cust})", 0,
                                 f"Office customer {cust} requests {ctype} on {sub_id}", pending)

    for i, (tool, kw) in enumerate(actions):
        kw = dict(kw)
        kw["idempotency_key"] = _idem(ticket_id, f"{ctype}{i}", wk)
        _call(world, tool, **kw)
    if ctype == "swap":
        _log(store, _week_label(now.date()), {"type": "swap", "sub": sub_id, "meal": meal})
    _reply(world, ticket_id, _change_reply(ctype, wk, after), _idem(ticket_id, "reply", wk))
    _status(world, ticket_id, "solved", _idem(ticket_id, "status", wk))
    return _handled(f"{ctype} applied for {wk}")


def _item_price(order, item):
    items = order.get("items") or order.get("lines") or order.get("meals") or []
    if not isinstance(items, list):
        items = []
    target = _norm(item)
    chosen = None
    if target:
        for it in items:
            if not isinstance(it, dict):
                continue
            for f in ("name", "title", "meal", "item", "id", "sku", "product", "meal_id"):
                s = _norm(it.get(f))
                if s and (s == target or target in s or s in target):
                    chosen = it
                    break
            if chosen:
                break
    if chosen is None and len(items) == 1 and isinstance(items[0], dict):
        chosen = items[0]
    if chosen is not None:
        for f in ("price", "amount", "unit_price", "unit_amount", "price_cents",
                  "unit_price_cents", "cost", "total", "value"):
            if chosen.get(f) is not None:
                a = _amt(chosen.get(f))
                if a:
                    return a
    for f in ("total", "total_price", "amount", "subtotal"):
        if order.get(f) is not None:
            a = _amt(order.get(f))
            if a:
                return a
    return 0


def _money_reply(typ, item, amount):
    what = item or "your meal"
    if typ == "missing":
        return (f"Hi! Sorry {what} was missing. We've refunded {_eur(amount)} to your card — "
                f"it lands in 3–5 business days (R5).")
    return (f"Hi! Sorry {what} arrived spoiled. We've added {_eur(amount)} store credit to your account (R6).")


def _missing_spoiled(world, store, p, now):
    tid = p.get("ticket_id")
    oid = p.get("order_id")
    typ = _norm(p.get("type"))
    item = p.get("item")
    photo = _photo_of(p)
    if not store.claim(f"evt:ms:{tid}:{oid}:{item}:{typ}"):
        return _handled("report already processed")
    cust = p.get("customer_id") or ""
    order = {}
    if not oid and cust:
        try:
            res = _call(world, "orders_search", customer=cust)
            ids = res.get("order_ids") or res.get("orders") or []
            if ids:
                first = ids[0]
                oid = first if isinstance(first, str) else (first.get("order_id") or first.get("id"))
        except Exception:
            pass
    if oid:
        order = _call(world, "orders_get", order_id=oid)
        cust = cust or order.get("customer_id") or ""
    dd = order.get("delivery_date") or order.get("delivered_at") or order.get("date")
    if dd:
        try:
            d0 = datetime.fromisoformat(str(dd).replace("Z", "+00:00")).date()
        except Exception:
            d0 = None
        if d0 and (now.date() - d0).days > 7:
            _reply(world, tid,
                   "Thanks for flagging this. Missing or damaged items need to be reported within 7 days "
                   "of delivery (R11), so we can't refund this one — sorry.", _idem(tid, "reply", "late"))
            _status(world, tid, "solved", _idem(tid, "status", "late"))
            return _handled("outside 7-day window")
    amount = _item_price(order, item)
    if not amount and oid:
        try:
            pay = _call(world, "payments_get", order_id=oid)
            amount = _amt(pay.get("amount") or pay.get("total") or pay.get("price"))
        except Exception:
            pass
    if typ == "spoiled" and not photo:
        _reply(world, tid,
               "So sorry about that. Could you send a photo of the spoiled item? Once we have it we'll add "
               "store credit for the meal (R6).", _idem(tid, "reply", "photo"))
        _status(world, tid, "pending", _idem(tid, "status", "photo"))
        return _handled("asked for photo")
    tool = "payments_refund" if typ == "missing" else "payments_issue_credit"
    reason = "Missing item refund (R5)" if typ == "missing" else "Spoiled item credit (R6)"
    ch = _approval_channel(cust, amount)
    if ch:
        pending = {"actions": [(tool, {"order_id": oid, "amount": amount, "reason": reason})],
                   "key": f"{typ}-{oid}-{item}", "reply": _money_reply(typ, item, amount)}
        return _request_approval(world, store, tid, ch, f"{typ} {item} on {oid}", amount, reason, pending)
    _call(world, tool, order_id=oid, amount=amount, reason=reason,
          idempotency_key=_idem(tid, typ, f"{oid}-{item}"))
    _log(store, _week_label(now.date()), {"type": typ, "order": oid, "item": item, "amount": amount})
    _reply(world, tid, _money_reply(typ, item, amount), _idem(tid, "reply", f"{typ}-{oid}"))
    _status(world, tid, "solved", _idem(tid, "status", f"{typ}-{oid}"))
    return _handled(f"{typ} handled")


def _ticket_created(world, store, p, now):
    tid = p.get("ticket_id")
    if not tid:
        return _handled("no ticket id")
    if not store.claim(f"evt:ticket.created:{tid}"):
        return _handled("ticket.created already processed")
    t = _call(world, "helpdesk_get_ticket", ticket_id=tid)
    cust = p.get("customer_id") or t.get("customer_id") or ""
    text = t.get("text") or p.get("message") or ""
    order_id = p.get("order_id") or t.get("order_id")
    sub_id = p.get("subscription_id") or t.get("subscription_id")
    store.set(f"ticket:{tid}", {"customer": cust, "office": str(cust).startswith("office-"),
                                "order": order_id, "sub": sub_id})

    orig = _find_original(world, store, tid, cust, order_id, sub_id)
    if orig:
        try:
            _call(world, "helpdesk_merge", ticket_id=tid, into_ticket_id=orig,
                  idempotency_key=_idem(tid, "merge", orig))
            store.set(f"duplicate:{tid}", orig)
            _status(world, tid, "solved", _idem(tid, "status", "merged"))
            tid = orig
        except Exception:
            pass

    kind = _classify(p, text)
    if kind in ("missing", "spoiled"):
        return _missing_spoiled(world, store, {
            "ticket_id": tid, "order_id": order_id, "customer_id": cust, "item": p.get("item"),
            "type": kind, "photo": _photo_of(p, t),
        }, now)
    if kind in ("skip", "pause", "cancel", "swap", "address"):
        return _do_change(world, store, tid, cust, sub_id, kind,
                          p.get("week"), p.get("meal"), p.get("address"), now)

    low = str(text).lower()
    if any(w in low for w in ("angry", "furious", "disgusting", "unacceptable", "complaint", "terrible")):
        try:
            _call(world, "ask_person", persona_id="roisin",
                  question=f"Upset customer {cust} on ticket {tid}: {str(text)[:200]}")
        except Exception:
            pass
    _reply(world, tid, "Thanks for getting in touch — we've passed this to a person who'll come back to you shortly.",
           _idem(tid, "reply", "handoff"))
    _status(world, tid, "pending", _idem(tid, "status", "handoff"))
    return _handled("routed to a person")


def _ticket_duplicate(world, store, p, now):
    tid = p.get("ticket_id")
    orig = p.get("original_ticket_id")
    if not store.claim(f"evt:ticket.duplicate:{tid}:{orig}"):
        return _handled("duplicate event already handled")
    _call(world, "helpdesk_merge", ticket_id=tid, into_ticket_id=orig,
          idempotency_key=_idem(tid, "merge", orig))
    store.set(f"duplicate:{tid}", orig)
    _status(world, tid, "solved", _idem(tid, "status", "merged"))
    return _handled(f"merged {tid} into {orig}")


def _subscription_change(world, store, p, now):
    sub_id = p.get("subscription_id")
    ctype = _norm(p.get("change_type"))
    tid = p.get("ticket_id") or f"sub-{sub_id}"
    if not store.claim(f"evt:subchange:{sub_id}:{ctype}:{p.get('week')}:{p.get('meal')}:{p.get('address')}"):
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
    if not store.claim(f"job:packing:{week}"):
        return _handled("packing report already filed")
    summary = p.get("summary") or _build_summary(store, week)
    _call(world, "kitchen_file_packing_report", week=week, summary=summary,
          idempotency_key=_idem("kitchen", "packing_report", week))
    store.set(f"report:{week}", summary)
    return _handled(f"packing report filed for {week}")


def _approval_request(world, store, p, now):
    ch = p.get("channel") or LIMIT_CH
    subj = p.get("subject") or "approval"
    amt = _amt(p.get("amount") or 0)
    reason = p.get("reason") or ""
    tid = p.get("ticket_id")
    if not store.claim(f"evt:approval.request:{ch}:{subj}:{amt}"):
        return _handled("approval already requested")
    res = _call(world, "teamchat_request_approval", channel=ch, subject=subj, amount=amt,
                reason=reason, idempotency_key=_idem(tid or "req", "approval", subj))
    aid = (res or {}).get("approval_id") or subj
    store.set(f"approval:{aid}", {"status": "pending", "ticket": tid})
    if tid:
        _status(world, tid, "pending", _idem(tid, "status", "pending"))
    return _deferred(f"approval {aid} requested")


def _approval_decided(world, store, p, now):
    aid = p.get("approval_id")
    decision = _norm(p.get("decision"))
    if not store.claim(f"evt:approval.decided:{aid}:{decision}"):
        return _handled("approval already processed")
    rec = store.get(f"approval:{aid}") or {}
    tid = rec.get("ticket") or p.get("ticket_id")
    if decision in ("approved", "approve", "yes", "ok", "granted"):
        pa = store.get(f"pending:{tid}") if tid else None
        if pa:
            if store.claim(f"action_done:{tid}:{pa.get('key')}"):
                for i, (tool, kw) in enumerate(pa.get("actions") or []):
                    kw = dict(kw)
                    kw["idempotency_key"] = _idem(tid, f"{pa.get('key')}-{i}", aid)
                    _call(world, tool, **kw)
            store.set(f"pending:{tid}", None)
            if pa.get("reply"):
                _reply(world, tid, pa["reply"], _idem(tid, "reply", aid))
            _status(world, tid, "solved", _idem(tid, "status", aid))
        store.set(f"approval:{aid}", {"status": "approved"})
        return _handled("approval executed")
    if tid:
        _reply(world, tid,
               "Thanks for your patience — that change wasn't approved, so nothing has been altered. "
               "Reply here and we'll find another way.", _idem(tid, "reply", aid))
        _status(world, tid, "solved", _idem(tid, "status", aid))
    store.set(f"approval:{aid}", {"status": "denied"})
    return _handled("approval denied")


def _refund_settled(world, store, p, now):
    rid = p.get("refund_id") or p.get("id")
    if not store.claim(f"evt:refund.settled:{rid}"):
        return _handled("refund already recorded")
    store.set(f"refund:{rid}", p)
    return _handled("refund recorded")


def _schedule(world, store, kind, p, now):
    job = _norm(p.get("job") or kind.split(".", 1)[-1])
    blob = (kind + " " + job).lower()
    period = p.get("week") or now.date().isoformat()
    if not store.claim(f"job:{job}:{period}"):
        return _handled(f"{job} already ran for {period}")
    if "packing" in blob or "weekly" in blob:
        week = p.get("week") or _week_label(now.date())
        summary = _build_summary(store, week)
        _call(world, "kitchen_file_packing_report", week=week, summary=summary,
              idempotency_key=_idem("kitchen", "packing_report", week))
        return _handled(f"packing report {week}")
    if "cutoff" in blob:
        _call(world, "kitchen_get_cutoffs")
        return _handled("cutoffs refreshed")
    if "reminder" in blob or "delivery" in blob:
        _call(world, "teamchat_post", channel="box-desk",
              text=f"Delivery-day reminder {now.date().isoformat()} — Tuesday/Thursday/Saturday boxes go out.",
              idempotency_key=_idem("job", "reminders", period))
        return _handled("reminders sent")
    return _handled(f"no-op schedule {job}")


def _escalate(world, store, p, kind, err):
    tid = p.get("ticket_id") or p.get("subscription_id") or p.get("order_id") or "unknown"
    key = f"escalate:{kind}:{tid}:{type(err).__name__}"
    if store.claim(key):
        try:
            world.call("teamchat_post", channel=LIMIT_CH,
                       text=f"Tool failure on {kind} ({tid}): {err}. Needs a person.",
                       idempotency_key=key)
        except Exception:
            pass
        if p.get("ticket_id"):
            try:
                world.call("helpdesk_set_status", ticket_id=p["ticket_id"], status="pending",
                           idempotency_key=_idem(p["ticket_id"], "status", "escalated"))
            except Exception:
                pass
    return _handled(f"escalated {kind} to a person")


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
        return _handled(f"unknown kind {kind}")
    except Exception as e:
        return _escalate(world, store, p, kind, e)


def poll(world, store):
    return None
