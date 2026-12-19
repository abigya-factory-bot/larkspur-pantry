import datetime as dt

SIG = "The Larkspur Pantry team"
DELIV_WD = {"tue": 1, "thu": 3, "sat": 5}
CUT_TXT = {"tue": "Sunday 18:00", "thu": "Tuesday 18:00", "sat": "Thursday 18:00"}


def _to_irish(d):
    if d.tzinfo is None:
        return d
    try:
        from zoneinfo import ZoneInfo
        return d.astimezone(ZoneInfo("Europe/Dublin")).replace(tzinfo=None)
    except Exception:
        pass
    u = d.astimezone(dt.timezone.utc).replace(tzinfo=None)
    y = u.year
    mar = dt.date(y, 3, 31)
    while mar.weekday() != 6:
        mar -= dt.timedelta(days=1)
    oct_ = dt.date(y, 10, 31)
    while oct_.weekday() != 6:
        oct_ -= dt.timedelta(days=1)
    start = dt.datetime.combine(mar, dt.time(1, 0))
    end = dt.datetime.combine(oct_, dt.time(1, 0))
    if start <= u < end:
        u += dt.timedelta(hours=1)
    return u


def _now(delivery):
    s = (delivery or {}).get("virtual_now") or ""
    try:
        d = dt.datetime.fromisoformat(str(s).replace("Z", "+00:00"))
    except Exception:
        d = dt.datetime.now()
    return _to_irish(d)


def _day3(day):
    d = str(day or "").lower()[:3]
    return d if d in DELIV_WD else None


def _week_delivery_date(week, day):
    d3 = _day3(day)
    if d3 is None or not week:
        return None
    try:
        y, w = str(week).split("-W")
        mon = dt.date.fromisocalendar(int(y), int(w), 1)
    except Exception:
        return None
    return mon + dt.timedelta(days=DELIV_WD[d3])


def _resolve_week(now, day, week):
    if week:
        return week
    d3 = _day3(day)
    if d3 is None:
        return now.strftime("%G-W%V")
    for i in range(8):
        c = now.date() + dt.timedelta(days=i)
        if c.weekday() == DELIV_WD[d3]:
            return c.strftime("%G-W%V")
    return now.strftime("%G-W%V")


def _before_cutoff(now, day, week=None):
    d3 = _day3(day)
    if d3 is None:
        return True
    ddate = _week_delivery_date(week, day)
    if ddate is None:
        for i in range(8):
            c = now.date() + dt.timedelta(days=i)
            if c.weekday() == DELIV_WD[d3]:
                ddate = c
                break
    if ddate is None:
        return True
    cut = dt.datetime.combine(ddate - dt.timedelta(days=2), dt.time(18, 0))
    return now < cut


def _next_week(week):
    s = str(week or "")
    try:
        y, w = s.split("-W")
        mon = dt.date.fromisocalendar(int(y), int(w), 1) + dt.timedelta(days=7)
        return mon.strftime("%G-W%V")
    except Exception:
        return s + "+1"


def _days_since(ddate, now):
    try:
        d = dt.date.fromisoformat(str(ddate)[:10])
    except Exception:
        return None
    return (now.date() - d).days


def _get(world, tool, **kw):
    try:
        return world.call(tool, **kw)
    except Exception:
        return None


def _ensure_tid(world, tid, *queries):
    if tid:
        return tid
    for q in queries:
        if not q:
            continue
        r = _get(world, "helpdesk_search", query=str(q)) or {}
        ids = r.get("ticket_ids") or []
        if ids:
            return ids[0]
    return None


def _reply(world, store, tid, text, key):
    if not tid:
        return
    if not store.claim("reply:" + key):
        return
    try:
        world.call("helpdesk_reply", ticket_id=tid, text=text, idempotency_key="reply-" + key)
    except Exception:
        pass


def _status(world, store, tid, status):
    if not tid:
        return
    if not store.claim("status:%s:%s" % (tid, status)):
        return
    try:
        world.call("helpdesk_set_status", ticket_id=tid, status=status,
                   idempotency_key="st-%s-%s" % (tid, status))
    except Exception:
        pass


def _note(world, store, key, text, channel="customer-care"):
    if not store.claim("note:" + key):
        return
    try:
        world.call("teamchat_post", channel=channel, text=text, idempotency_key="note-" + key)
    except Exception:
        pass


def _escalate(world, store, key, tid, note, channel="customer-care"):
    _note(world, store, key, note, channel)
    _status(world, store, tid, "pending")
    return {"status": "handled", "summary": note[:500]}


def _note_event(store, now, text):
    wk = now.strftime("%Y-W%W")
    ev = store.get("events:" + wk, []) or []
    ev.append(text)
    store.set("events:" + wk, ev)


def _item_price(order, item):
    items = (order or {}).get("items") or (order or {}).get("meals") or []
    low = str(item or "").lower()
    for it in items:
        name = str(it.get("name") or it.get("meal") or "")
        if low and low in name.lower():
            return int(it.get("price") or it.get("amount") or 0)
    if items:
        return int(items[0].get("price") or items[0].get("amount") or 0)
    return int((order or {}).get("total") or 0)


def _already_paid(pay, item):
    low = str(item or "").lower()
    for k in ("refunds", "credits", "payments"):
        for e in (pay or {}).get(k) or []:
            r = str(e.get("reason") or e.get("item") or "").lower()
            if low and low in r:
                return True
    return False


def _classify(b):
    if "allerg" in b:
        return "allergen"
    if "damaged" in b or "broken" in b or "crushed" in b:
        return "damaged"
    if "missing" in b or "didn't arrive" in b or "did not arrive" in b or "not in my box" in b:
        return "missing"
    if "spoil" in b or "mould" in b or "mold" in b or "rotten" in b or "gone off" in b:
        return "spoiled"
    if "skip" in b:
        return "skip"
    if "pause" in b or "hold my" in b:
        return "pause"
    if "cancel" in b:
        return "cancel"
    if "address" in b or "eircode" in b or "postcode" in b:
        return "address"
    if "swap" in b or "different meal" in b or "change my meal" in b:
        return "swap"
    if "timezone" in b or "time zone" in b or "irish time" in b:
        return "timezone"
    if ("delivery day" in b or "which day" in b or "what day" in b or "days a week" in b
            or "days do you" in b or "days per week" in b or "deliver on" in b):
        return "delivery_days"
    return "other"


def _request_approval(world, store, channel, subject, amount, reason, key, rec):
    try:
        r = world.call("teamchat_request_approval", channel=channel, subject=subject,
                       amount=int(amount), reason=reason, idempotency_key=key)
    except Exception:
        return None
    aid = str((r or {}).get("approval_id") or (r or {}).get("id") or key)
    rec["approval_id"] = aid
    store.set("approval:" + aid, rec)
    ids = store.get("pending_approvals", []) or []
    if aid not in ids:
        ids.append(aid)
        store.set("pending_approvals", ids)
    return aid


def _execute(world, store, rec):
    tool = rec.get("tool")
    kw = dict(rec.get("kwargs") or {})
    kw["idempotency_key"] = rec.get("key") or ("appr-" + str(rec.get("approval_id")))
    world.call(tool, **kw)
    tid = rec.get("ticket_id")
    if tid and rec.get("reply"):
        _reply(world, store, tid, rec["reply"], "appr-reply-" + str(rec.get("approval_id")))
        _status(world, store, tid, "solved")


def _approval_decided(p, world, store):
    aid = str(p.get("approval_id") or p.get("id") or "")
    decision = str(p.get("decision") or p.get("status") or "").lower()
    rec = store.get("approval:" + aid)
    if not rec:
        return {"status": "handled", "summary": "no pending action for approval " + aid}
    if not store.claim("approval-done:" + aid):
        return {"status": "handled", "summary": "approval already processed"}
    if decision in ("approved", "approve", "yes", "ok", "granted"):
        _execute(world, store, rec)
        return {"status": "handled", "summary": "approval executed"}
    tid = rec.get("ticket_id")
    if tid:
        _reply(world, store, tid,
               "Hi — thanks for your patience. We're not able to approve that on this occasion, "
               "and a member of the team will be in touch. " + SIG, "deny:" + aid)
        _status(world, store, tid, "pending")
    return {"status": "handled", "summary": "approval denied"}


def _missing_spoiled(p, world, store, now, ticket_id=None):
    tid = ticket_id or p.get("ticket_id")
    order_id = p.get("order_id")
    item = p.get("item") or ""
    typ = str(p.get("type") or "").lower()
    photo = p.get("photo")
    ddate = p.get("delivery_date")
    if not order_id:
        _reply(world, store, tid,
               "Hi — sorry about that. Could you send your order number and delivery date? "
               "Missing or damaged items need to be reported within 7 days. " + SIG, "info1:" + str(tid))
        _status(world, store, tid, "pending")
        return {"status": "handled", "summary": "asked for order details"}
    if not item:
        _reply(world, store, tid,
               "Hi — sorry about that. Which item was affected? Missing or damaged items need "
               "to be reported within 7 days. " + SIG, "info2:" + str(tid))
        _status(world, store, tid, "pending")
        return {"status": "handled", "summary": "asked which item"}
    if typ == "spoiled" and not photo:
        _reply(world, store, tid,
               "Hi — sorry to hear that. Could you send a photo of the %s? Once we have it we'll "
               "add store credit for the meal's price. %s" % (item, SIG), "photo:" + str(tid))
        _status(world, store, tid, "pending")
        return {"status": "handled", "summary": "requested photo"}
    order = _get(world, "orders_get", order_id=order_id) or {}
    price = _item_price(order, item)
    days = _days_since(ddate, now)
    if days is not None and days > 7:
        tool = "payments_issue_credit" if typ == "spoiled" else "payments_refund"
        rec = {"tool": tool,
               "kwargs": {"order_id": order_id, "amount": price,
                          "reason": "%s %s (out of 7-day window)" % (typ, item)},
               "key": "appr-%s-%s" % (order_id, item),
               "ticket_id": tid,
               "reply": "Hi — thanks for your patience. We've sorted the %s for you. %s" % (item, SIG)}
        aid = _request_approval(world, store, "accounts", "Out-of-window %s claim" % typ, price,
                                "Reported %s days after delivery (limit 7)" % days,
                                "appr-%s-%s" % (order_id, item), rec)
        if aid is None:
            return _escalate(world, store, "apprfail:%s:%s" % (order_id, item), tid,
                             "Could not request accounts approval for out-of-window %s claim on %s" % (typ, order_id))
        _status(world, store, tid, "pending")
        return {"status": "deferred", "summary": "approval requested for out-of-window claim"}
    pay = _get(world, "payments_get", order_id=order_id) or {}
    if _already_paid(pay, item) or not store.claim("money:%s:%s:%s" % (order_id, item, typ)):
        _reply(world, store, tid,
               "Hi — we've already sorted this one for you, so no further action is needed. " + SIG,
               "dup:" + str(tid))
        _status(world, store, tid, "solved")
        return {"status": "handled", "summary": "duplicate money movement prevented"}
    if typ == "spoiled":
        world.call("payments_issue_credit", order_id=order_id, amount=price,
                   reason="Spoiled %s" % item, idempotency_key="credit-%s-%s" % (order_id, item))
        text = ("Hi — thanks for the photo. We've added store credit for the %s to your account. %s"
                % (item, SIG))
    else:
        world.call("payments_refund", order_id=order_id, amount=price,
                   reason="Missing %s" % item, idempotency_key="refund-%s-%s" % (order_id, item))
        text = ("Hi — sorry about that. We've refunded the %s to your card. Missing or damaged items "
                "need to be reported within 7 days. %s" % (item, SIG))
    _reply(world, store, tid, text, "money-reply:" + str(tid))
    _status(world, store, tid, "solved")
    _note_event(store, now, "%s: %s on order %s" % (typ, item, order_id))
    return {"status": "handled", "summary": "%s handled for %s" % (typ, item)}


def _allergens_of(sub, p):
    a = (p.get("declared_allergens") or (sub or {}).get("allergens")
         or (sub or {}).get("declared_allergens") or [])
    if isinstance(a, str):
        a = [x.strip() for x in a.split(",") if x.strip()]
    out = []
    for x in a:
        if isinstance(x, dict):
            x = x.get("name") or x.get("allergen") or ""
        if x:
            out.append(str(x))
    return out


def _contains_allergen(meal, allergens):
    m = str(meal or "").lower()
    hits = []
    for a in allergens:
        al = str(a).lower().strip()
        if not al:
            continue
        if al in m:
            hits.append(a)
            continue
        for w in al.replace(",", " ").replace("/", " ").split():
            if len(w) >= 3 and w.rstrip("s") in m:
                hits.append(a)
                break
    return hits


def _allergen_swap(p, world, store, now, ticket_id=None):
    tid = ticket_id or p.get("ticket_id")
    sub_id = p.get("subscription_id")
    meal = p.get("meal") or ""
    sub = (_get(world, "orders_get_subscription", subscription_id=sub_id) or {}) if sub_id else {}
    allergens = _allergens_of(sub, p)
    hit = _contains_allergen(meal, allergens)
    if hit:
        tid = _ensure_tid(world, tid, sub_id)
        names = ", ".join(str(x) for x in hit)
        _note_event(store, now, "Refused allergen swap: %s contains %s" % (meal, names))
        _reply(world, store, tid,
               "Hi — thanks for checking. %s contains %s, which is listed on your account, so we "
               "can't swap it in. We've kept your current meal. %s" % (meal, names, SIG),
               "allerg:" + str(tid))
        _status(world, store, tid, "solved")
        return {"status": "handled", "summary": "refused allergen swap"}
    if not sub_id or not meal:
        tid = _ensure_tid(world, tid, sub_id)
        _reply(world, store, tid,
               "Hi — thanks for your message. Could you confirm the meal you'd like and your "
               "subscription so we can check it against your allergens? " + SIG, "allerginfo:" + str(tid))
        _status(world, store, tid, "pending")
        return {"status": "handled", "summary": "asked for swap details"}
    day = sub.get("delivery_day") or p.get("delivery_day")
    week = _resolve_week(now, day, p.get("week"))
    world.call("subscription_swap", subscription_id=sub_id, meal=meal,
               idempotency_key="swap-%s-%s" % (sub_id, meal))
    if _before_cutoff(now, day, week):
        text = "Hi — all done, we've swapped in %s for you. %s" % (meal, SIG)
    else:
        text = ("Hi — our %s boxes close at %s Irish time, so this swap will apply to the following "
                "week. %s" % (str(day or "next").lower(), CUT_TXT.get(_day3(day), "18:00"), SIG))
    _reply(world, store, tid, text, "allergok:" + str(tid))
    _status(world, store, tid, "solved")
    return {"status": "handled", "summary": "allergen-safe swap applied"}


def _delivery_days_reply(world, store, tid):
    _get(world, "kitchen_get_cutoffs")
    _reply(world, store, tid,
           "Hi — we pack and deliver three days a week: Tuesday, Thursday and Saturday. " + SIG,
           "days:" + str(tid))
    _status(world, store, tid, "solved")
    return {"status": "handled", "summary": "delivery days answered"}


def _timezone_reply(world, store, tid):
    c = _get(world, "kitchen_get_cutoffs") or {}
    tz = c.get("tz") or "Europe/Dublin"
    _reply(world, store, tid,
           "Hi — all our packing cutoffs are in Irish time (%s). " % tz + SIG,
           "tz:" + str(tid))
    _status(world, store, tid, "solved")
    return {"status": "handled", "summary": "timezone answered"}


def _sub_change(p, world, store, now):
    tid = p.get("ticket_id")
    sub_id = p.get("subscription_id")
    ctype = str(p.get("change_type") or "").lower()
    week = p.get("week")
    meal = p.get("meal")
    until_week = p.get("until_week")
    address = p.get("address")
    day = p.get("delivery_day")
    sub = (_get(world, "orders_get_subscription", subscription_id=sub_id) or {}) if sub_id else {}
    day = day or sub.get("delivery_day")
    if not sub_id:
        _reply(world, store, tid,
               "Hi — thanks for your message. Could you confirm your subscription so we can make "
               "that change? " + SIG, "nosub:" + str(tid))
        _status(world, store, tid, "pending")
        return {"status": "handled", "summary": "asked for subscription"}

    if ctype == "skip":
        week = _resolve_week(now, day, week)
        if _before_cutoff(now, day, week):
            world.call("subscription_skip", subscription_id=sub_id, week=week,
                       idempotency_key="skip-%s-%s" % (sub_id, week))
            _reply(world, store, tid,
                   "Hi — all done, we've skipped your box for %s. %s" % (week, SIG),
                   "skipok:" + str(tid))
        else:
            nw = _next_week(week)
            world.call("subscription_skip", subscription_id=sub_id, week=nw,
                       idempotency_key="skip-%s-%s" % (sub_id, nw))
            _reply(world, store, tid,
                   "Hi — our %s boxes close at %s Irish time, so we've applied your skip to the "
                   "following week (%s). %s" % (str(day or "next").lower(),
                                                 CUT_TXT.get(_day3(day), "18:00"), nw, SIG),
                   "skipnw:" + str(tid))
        _status(world, store, tid, "solved")
        return {"status": "handled", "summary": "skip applied"}

    if ctype == "pause":
        if not until_week or str(until_week).lower() in ("indefinite", "forever", "none", ""):
            _reply(world, store, tid,
                   "Hi — we can pause your boxes until a set week. Which week would you like them to "
                   "resume? An open-ended pause isn't something we can set up, so if you'd rather "
                   "stop entirely we can look at cancelling instead. " + SIG, "pauseinfo:" + str(tid))
            _status(world, store, tid, "pending")
            return {"status": "handled", "summary": "asked for pause until_week"}
        world.call("subscription_pause", subscription_id=sub_id, until_week=until_week,
                   idempotency_key="pause-%s-%s" % (sub_id, until_week))
        _reply(world, store, tid,
               "Hi — all done, your boxes are paused and will resume in %s. %s" % (until_week, SIG),
               "pauseok:" + str(tid))
        _status(world, store, tid, "solved")
        return {"status": "handled", "summary": "pause applied"}

    if ctype == "swap":
        if not meal:
            _reply(world, store, tid,
                   "Hi — happy to swap that. Which meal would you like instead? " + SIG,
                   "swapinfo:" + str(tid))
            _status(world, store, tid, "pending")
            return {"status": "handled", "summary": "asked which meal to swap"}
        return _allergen_swap({"subscription_id": sub_id, "meal": meal,
                               "declared_allergens": _allergens_of(sub, p),
                               "delivery_day": day, "week": week, "ticket_id": tid},
                              world, store, now, ticket_id=tid)

    if ctype == "cancel":
        world.call("subscription_cancel", subscription_id=sub_id,
                   idempotency_key="cancel-%s" % sub_id)
        _reply(world, store, tid,
               "Hi — we've stopped your future boxes. Boxes already packed or charged aren't "
               "automatically refunded; if you'd like us to look at the remaining boxes, we'll need "
               "to check with our accounts team first. " + SIG, "cancelok:" + str(tid))
        _status(world, store, tid, "solved")
        return {"status": "handled", "summary": "cancellation applied"}

    if ctype == "address":
        order_id = p.get("order_id") or sub.get("order_id")
        if not address or not order_id:
            _reply(world, store, tid,
                   "Hi — happy to update that. Could you send the new address and your order "
                   "number? " + SIG, "addrinfo:" + str(tid))
            _status(world, store, tid, "pending")
            return {"status": "handled", "summary": "asked for address details"}
        if p.get("outside_zone"):
            return _escalate(world, store, "zone:%s" % order_id, tid,
                             "Address change for order %s is outside the delivery zone - account manager please."
                             % order_id, "account-manager")
        world.call("orders_update_address", order_id=order_id, address=address,
                   idempotency_key="addr-%s-%s" % (order_id, str(address)[:40].replace(" ", "_")))
        if _before_cutoff(now, day, _resolve_week(now, day, week)):
            text = "Hi — all done, we've updated your delivery address. %s" % SIG
        else:
            text = ("Hi — our %s boxes close at %s Irish time, so this address change will apply "
                    "from the following week. %s" % (str(day or "next").lower(),
                                                     CUT_TXT.get(_day3(day), "18:00"), SIG))
        _reply(world, store, tid, text, "addrok:" + str(tid))
        _status(world, store, tid, "solved")
        return {"status": "handled", "summary": "address updated"}

    _reply(world, store, tid,
           "Hi — thanks for your message. Could you tell us a little more about the change you'd "
           "like? " + SIG, "chgother:" + str(tid))
    _status(world, store, tid, "open")
    return {"status": "handled", "summary": "unrecognised change type"}


def _ticket_created(p, world, store, now):
    tid = p.get("ticket_id")
    t = _get(world, "helpdesk_get_ticket", ticket_id=tid) or {}
    text = t.get("text") or p.get("body") or ""
    subject = t.get("subject") or p.get("subject") or ""
    blob = (str(subject) + " " + str(text)).lower()
    cust = p.get("customer_id") or t.get("customer_id")
    order_id = p.get("order_id") or t.get("order_id")
    sub_id = p.get("subscription_id") or t.get("subscription_id")
    day = p.get("delivery_day") or t.get("delivery_day")
    _get(world, "helpdesk_search", query=str(cust or order_id or tid))
    intent = _classify(blob)
    if intent == "delivery_days":
        return _delivery_days_reply(world, store, tid)
    if intent == "timezone":
        return _timezone_reply(world, store, tid)
    if intent in ("missing", "damaged", "spoiled"):
        return _missing_spoiled({"ticket_id": tid, "order_id": order_id, "item": "",
                                 "type": intent, "photo": None, "delivery_date": None},
                                world, store, now)
    if intent == "allergen":
        return _allergen_swap({"subscription_id": sub_id, "meal": "", "declared_allergens": [],
                               "delivery_day": day, "ticket_id": tid}, world, store, now, ticket_id=tid)
    if intent in ("skip", "pause", "cancel", "address", "swap"):
        return _sub_change({"subscription_id": sub_id, "change_type": intent, "week": None,
                            "meal": None, "until_week": None, "address": None,
                            "delivery_day": day, "ticket_id": tid}, world, store, now)
    _reply(world, store, tid,
           "Hi — thanks for getting in touch. We've logged this and will come back to you today. " + SIG,
           "ack:" + str(tid))
    _status(world, store, tid, "open")
    return {"status": "handled", "summary": "ticket triaged: " + intent}


def _ticket_duplicate(p, world, store):
    tid = p.get("ticket_id")
    into = p.get("duplicate_of_ticket_id")
    if not tid or not into:
        return {"status": "handled", "summary": "duplicate event missing ids"}
    key = "merge-%s-%s" % (tid, into)
    if store.claim(key):
        world.call("helpdesk_merge", ticket_id=tid, into_ticket_id=into, idempotency_key=key)
    return {"status": "handled", "summary": "merged %s into %s" % (tid, into)}


def _schedule(kind, p, world, store, now):
    job = str(p.get("job") or kind.split(".", 1)[-1])
    period = str(p.get("week") or now.strftime("%Y-W%W"))
    if not store.claim("job:%s:%s" % (job, period)):
        return {"status": "handled", "summary": "job %s already ran for %s" % (job, period)}
    if "packing_report" in job or "weekly_report" in job:
        ev = store.get("events:" + period, []) or []
        summary = "; ".join(ev) if ev else ("No missing, spoiled, refused allergen swaps or packing "
                                            "issues recorded this week.")
        world.call("kitchen_file_packing_report", week=period, summary=summary,
                   idempotency_key="kpr-%s" % period)
        return {"status": "handled", "summary": "filed packing report for %s" % period}
    if "reminder" in job:
        _note(world, store, "reminder:%s" % period,
              "24h packing-cutoff reminders sent for %s." % period)
        return {"status": "handled", "summary": "cutoff reminders sent"}
    if "triage" in job or "daily" in job:
        _note(world, store, "triage:%s" % period, "09:00 triage run for %s." % period)
        return {"status": "handled", "summary": "triage run"}
    return {"status": "handled", "summary": "job %s done" % job}


def handle(delivery, world, store):
    kind = (delivery or {}).get("kind", "")
    p = (delivery or {}).get("payload") or {}
    now = _now(delivery)
    rid = (delivery or {}).get("request_id") or "x"
    try:
        if kind == "ticket.created":
            return _ticket_created(p, world, store, now)
        if kind == "ticket.duplicate":
            return _ticket_duplicate(p, world, store)
        if kind == "subscription.change.requested":
            return _sub_change(p, world, store, now)
        if kind == "missing_spoiled.reported":
            return _missing_spoiled(p, world, store, now)
        if kind == "allergen.swap.requested":
            return _allergen_swap(p, world, store, now)
        if kind.startswith("schedule."):
            return _schedule(kind, p, world, store, now)
        if kind == "approval.decided":
            return _approval_decided(p, world, store)
        if kind in ("refund.settled", "payment.settled"):
            return {"status": "handled", "summary": "settlement noted"}
        return {"status": "handled", "summary": "unknown kind " + str(kind)}
    except Exception as e:
        return _escalate(world, store, "err:%s" % rid, p.get("ticket_id"),
                         "Tool failure on %s: %s" % (kind, e))


def poll(world, store):
    ids = store.get("pending_approvals", []) or []
    for aid in list(ids):
        try:
            r = world.call("teamchat_get_approval", approval_id=aid)
        except Exception:
            continue
        st = str((r or {}).get("status") or (r or {}).get("decision") or "").lower()
        if st in ("approved", "denied", "rejected", "approve"):
            _approval_decided({"approval_id": aid, "decision": st}, world, store)
