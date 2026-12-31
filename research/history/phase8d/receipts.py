"""One arm/cohort. Host inventory includes failed, repeated and transferred calls."""

import cost7


def total(inventory, events, verified, day):
    calls = {}
    for event in events:
        if event.get("kind") == "aggregate":
            continue
        cid = event.get("id")
        if not cid or cid not in inventory or event.get("kind") != "terminal":
            return None
        if cid in calls and calls[cid] != event:
            return None
        calls[cid] = event
    if not calls or calls.keys() != inventory.keys() or not verified:
        return None
    charge = 0
    for cid, x in calls.items():
        expected = inventory[cid]
        if any(
            not x.get(k) or expected.get(k) != x[k]
            for k in ("task", "attempt", "role", "model", "effort", "tier")
        ):
            return None
        if (
            x["tier"] != "standard"
            or x.get("card") != cost7.CAT["version"]
            or not cost7.CAT["checked"] <= day < cost7.CAT["review_after"]
        ):
            return None
        if type(x.get("ms")) != int or x["ms"] < 0 or None in cost7.numbers(x):
            return None
        amount = cost7.price(x["model"], x["tier"], x, day=day)
        if amount is None:
            return None
        charge += amount[0]
    if not set(verified) <= {x["task"] for x in calls.values()}:
        return None
    return charge / len(set(verified))
