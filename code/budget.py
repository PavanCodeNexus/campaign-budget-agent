"""Compute placement metrics and enforce rollout limits."""

from collections import defaultdict
from decimal import Decimal, ROUND_DOWN
from operator import ge, le


def money(value):
    return Decimal(str(value))


def measured(report, cutoff, *fields):
    if not report:
        return "unavailable"
    complete = all(report[field] is not None for field in fields)
    if report["settles_on"] and report["settles_on"] > cutoff:
        return "partial_window" if complete else "pending"
    return "confirmed" if complete else "pending"


def combined_status(states):
    return next((status for status in ("unavailable", "pending", "partial_window") if status in states),
                "confirmed")


def placement_key(item):
    return item["scope"]["scope_id"], item["ad"]["ad_id"]


def assess(deliveries, request, terms):
    first = deliveries[0]
    cutoff = request["as_of"]
    objective = request["objective"]
    outcomes = [item["outcome"] for item in deliveries]
    reviews = [item["secondary"] for item in deliveries]
    primary_status = combined_status([measured(row, cutoff, "count") for row in outcomes])
    secondary_status = combined_status([measured(row, cutoff, "numerator", "denominator") for row in reviews])
    if any(row and row["denominator"] == 0 for row in reviews):
        secondary_status = "unavailable"
    if len({row["window_days"] for row in reviews if row}) > 1:
        secondary_status = "unavailable"

    spend = sum((money(item["delivery"]["spend_usd"]) for item in deliveries), Decimal(0))
    count = sum(row["count"] for row in outcomes) if primary_status in {"confirmed", "partial_window"} else None
    rate = None
    if secondary_status in {"confirmed", "partial_window"}:
        rate = money(sum(row["numerator"] for row in reviews)) * 100 / sum(row["denominator"] for row in reviews)
    operator, limit = request["secondary_operator"], money(request["secondary_limit_pct"])
    passes = {"<=": le, ">=": ge}[operator](rate, limit) if secondary_status == "confirmed" else None
    gap = None
    if passes is not None:
        difference = rate - limit if operator == "<=" else limit - rate
        gap = max(Decimal(0), difference)

    efficiency = money(count) / spend if count is not None and spend > 0 else None
    contribution = terms["unit_contributions"].get(placement_key(first))
    incentive = money(request["incentive_cost_usd"] or 0)
    primary = {"name": objective, "status": primary_status, "unit": "USD",
               "observed_spend_usd": float(spend), "qualifying_outcomes": count}
    score = efficiency
    if objective == "cost_per_outcome":
        value = spend / count if count else None
    elif objective == "max_confirmed_outcomes":
        value = count
        primary["unit"] = "outcomes"
    elif objective == "net_value":
        value = count * (contribution - incentive) - spend if count is not None and contribution is not None else None
        score = value / spend if value is not None and spend > 0 else None
        primary["unit_contribution_usd"] = display(contribution)
        primary["incentive_per_outcome_usd"] = display(incentive)
    else:
        raise ValueError(f"Unknown objective: {objective}")
    if value is None and primary_status == "confirmed":
        primary["status"] = "unavailable"
    primary["value"] = display(value)

    metric = dict(
        ad_variant_id=first["ad"]["ad_id"], scope={"scope_id": first["scope"]["scope_id"]},
        primary=primary,
        secondary={"name": request["secondary_metric"], "value": display(rate), "unit": "percent",
                   "status": secondary_status, "operator": operator, "limit": float(limit),
                   "meets_limit": passes, "guardrail_gap_pp": display(gap),
                   "relative_change_pct": display(100 * gap / rate) if gap is not None and rate > 0 else None},
    )
    return first | {"metric": metric, "score": score, "efficiency": efficiency, "observed_spend": spend,
                    "contribution": contribution, "incentive": incentive, "passes": passes}


def display(value):
    return float(round(value, 4)) if value is not None else None


def assess_placements(deliveries, request, terms):
    groups = defaultdict(list)
    for item in deliveries:
        groups[placement_key(item)].append(item)
    return [assess(group, request, terms) for group in groups.values()]


def placement_cap(item, budget):
    scope = item["scope"]
    cap = budget if scope["max_spend_usd"] is None else money(scope["max_spend_usd"])
    limit = item["limit"]
    if limit:
        if limit["max_spend_usd"] is not None:
            cap = min(cap, money(limit["max_spend_usd"]))
        if limit["remaining_capacity"] is not None:
            count = item["metric"]["primary"]["qualifying_outcomes"]
            capacity_spend = money(limit["remaining_capacity"]) * item["observed_spend"] / count if count else Decimal(0)
            cap = min(cap, capacity_spend.quantize(Decimal("0.01"), rounding=ROUND_DOWN))
    return cap


def clearance_label(ad, detail=""):
    if not ad.get("media_path") and "required video" in detail.lower():
        return "placement requirement not met: required video missing"
    if not ad.get("media_path") and detail and "unverified" not in detail.lower():
        return "text compliance not met"
    return "visual approval not verified" if ad.get("media_path") else "text compliance not verified"


def blocked_reason(item, request, terms, budget):
    scope, ad = item["scope"], item["ad"]
    if scope["eligible"] != 1 or ad["ad_source"] != "campaign" or ad["campaign_id"] != request["campaign_id"]:
        return "placement is outside eligible client inventory"
    check = terms.get("clearance", {}).get(ad["ad_id"])
    if check and not check["approved"]:
        return clearance_label(ad, check["detail"]) + ": " + check["detail"]
    if item["passes"] is None:
        return "secondary evidence is " + item["metric"]["secondary"]["status"]
    if item["passes"] is False:
        secondary = item["metric"]["secondary"]
        direction = "decrease" if request["secondary_operator"] == "<=" else "increase"
        change = secondary["relative_change_pct"]
        relative = f" ({change:g}% relative)" if change is not None else ""
        return f"secondary rate needs a {secondary['guardrail_gap_pp']:g}-percentage-point {direction}{relative}"
    primary = item["metric"]["primary"]
    if primary["status"] != "confirmed" or item["score"] is None:
        return "primary evidence or required unit economics are insufficient"
    if not item["efficiency"] or primary["qualifying_outcomes"] < terms["minimum_outcomes"]:
        return "confirmed qualifying outcomes do not support the requested evidence minimum"
    if item["score"] <= 0:
        return "observed contribution does not support positive marginal net value"
    if placement_cap(item, budget) <= 0:
        return "no placement capacity is available"
    return None


def allocate(placements, request, terms):
    budget = money(request["budget_usd"])
    reasons = {placement_key(item): blocked_reason(item, request, terms, budget) for item in placements}
    candidates = [item for item in placements if reasons[placement_key(item)] is None]
    if terms.get("offers"):
        from offers import choose
        inventory = {(p["scope"]["region"], p["ad"]["ad_id"]): p for p in candidates}
        caps = {k: placement_cap(p, budget) for k, p in inventory.items()}
        winner = choose(terms["offers"], request, caps)
        terms["selected_offers"] = winner
        bookings = [(inventory[part.region, part.ad_id], money(part.amount))
                    for offer in winner for part in offer.markets]
        for item in candidates:
            if not any(item is p for p, _ in bookings):
                reasons[placement_key(item)] = "outside the selected fixed offers"
        return bookings, budget - sum(amount for _, amount in bookings), reasons
    if terms["booking"] != "divisible":
        return allocate_one_block(candidates, budget, terms["booking"], request["objective"], reasons)
    remaining = budget
    spent = defaultdict(Decimal)
    allocations = []
    for item in sorted(candidates, key=lambda row: (-row["score"], placement_key(row))):
        scope = item["scope"]
        scope_id = scope["scope_id"]
        scope_cap = budget if scope["max_spend_usd"] is None else money(scope["max_spend_usd"])
        amount = min(remaining, scope_cap - spent[scope_id], placement_cap(item, budget))
        if amount > 0:
            allocations.append((item, amount))
            spent[scope_id] += amount
            remaining -= amount
        else:
            reasons[placement_key(item)] = "request budget or shared scope cap is already allocated"
    return allocations, remaining, reasons


def allocate_one_block(candidates, budget, booking, objective, reasons):
    options = []
    for item in candidates:
        key = placement_key(item)
        limit = item["limit"]
        if booking == "full_budget":
            amount = budget
        elif limit and limit["max_spend_usd"] is not None:
            amount = money(limit["max_spend_usd"])
        else:
            reasons[key] = "no visible signed block price"
            continue
        count = int(amount * item["metric"]["primary"]["qualifying_outcomes"] / item["observed_spend"])
        value = count
        if objective == "net_value":
            value = count * (item["contribution"] - item["incentive"]) - amount
        item["metric"]["primary"]["booking_forecast"] = {
            "status": "projected", "price_usd": float(amount), "qualifying_outcomes": count,
            "net_value_usd": float(value) if objective == "net_value" else None,
        }
        if amount > min(budget, placement_cap(item, budget)):
            reasons[key] = "full block exceeds available budget or capacity"
        elif value <= 0:
            reasons[key] = "whole-outcome projection does not support this booking"
        else:
            options.append((value, amount, key, item))
    if not options:
        return [], budget, reasons
    _, amount, key, item = min(options, key=lambda option: (-option[0], option[1], option[2]))
    for _, _, other_key, _ in options:
        if other_key != key:
            reasons[other_key] = "another complete booking has the stronger projected result"
    return [(item, amount)], budget - amount, reasons
