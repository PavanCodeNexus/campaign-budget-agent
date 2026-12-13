"""Independent checks against the visible evidence collected by the graph."""

from collections import defaultdict
from decimal import Decimal
from evidence import reference_ids
from evaluation.claims import check_claims, text_approval_errors


def key(record):
    return record["scope"]["scope_id"], record["ad_variant_id"]


def evaluate(request, evidence, terms, row):
    errors = []
    groups = defaultdict(list)
    arms = defaultdict(set)
    cutoff = request["as_of"]
    valid = {request["case_id"], request["campaign_id"]}
    valid.update(scope["scope_id"] for scope in evidence["scopes"])
    if row["case_id"] != request["case_id"] or evidence["brief_id"] != request["campaign_id"]:
        errors.append("Wrong request or brief")
    for item in evidence["placements"]:
        scope, ad, delivery = item["scope"], item["ad"], item["delivery"]
        groups[scope["scope_id"], ad["ad_id"]].append(item)
        valid.update([ad["ad_id"], delivery["delivery_id"]])
        if (scope["case_id"] != request["case_id"] or delivery["scope_id"] != scope["scope_id"]
                or delivery["ad_id"] != ad["ad_id"] or delivery["delivery_date"] > cutoff):
            errors.append("Invalid scope, ad or delivery date")
        for report in filter(None, [item["outcome"], item["secondary"], item["limit"],
                                    *item["arms"], *item["segments"]]):
            if report["reported_on"] > cutoff or report.get("effective_on", cutoff) > cutoff:
                errors.append("Evidence after cutoff")
            if report.get("delivery_id", delivery["delivery_id"]) != delivery["delivery_id"]:
                errors.append("Report linked to another delivery")
            for field in ("report_id", "limit_id", "comparison_id", "segment_report_id"):
                if field in report:
                    valid.add(report[field])
        for arm in item["arms"]:
            arms[arm["comparison_id"]].add(arm["arm_id"])

    for peer in evidence.get("peers", []):
        ad, delivery, scope = peer["ad"], peer["delivery"], peer["scope"]
        if (delivery["delivery_id"] not in reference_ids(request) or delivery["delivery_date"] > cutoff
                or ad["ad_source"] != "peer" or ad["campaign_id"] != request["campaign_id"]
                or delivery["ad_id"] != ad["ad_id"] or scope["case_id"] is not None
                or scope["scope_id"] != delivery["scope_id"]):
            errors.append("Invalid peer reference")
        valid.update([ad["ad_id"], delivery["delivery_id"]])
    refs = {ref["source_id"] for ref in row["evidence_refs_json"]}
    if refs - valid or not {request["case_id"], request["campaign_id"]} <= refs:
        errors.append("Unresolved or missing evidence references")
    metrics = {key(m): m for m in row["decision_metrics_json"]}
    if set(metrics) != set(groups) or len(metrics) != len(row["decision_metrics_json"]):
        errors.append("Placement metric coverage differs from evidence")
    spend_by_scope = defaultdict(Decimal)
    booked = set()
    amounts = {}
    for allocation in row["allocations_json"]:
        pair = key(allocation)
        amount = Decimal(str(allocation["allocation_usd"]))
        if pair in booked or pair not in groups or amount <= 0:
            errors.append("Duplicate, unsupported or invalid booking")
            continue
        booked.add(pair)
        amounts[pair] = amount
        spend_by_scope[pair[0]] += amount
        item = groups[pair][0]
        scope, ad, limit = item["scope"], item["ad"], item["limit"]
        if terms["booking"] == "signed_block" and (not limit or limit["max_spend_usd"] is None
                                                  or amount != Decimal(str(limit["max_spend_usd"]))):
            errors.append("Signed block was split or mispriced")
        if terms["booking"] == "full_budget" and amount != Decimal(request["budget_usd"]):
            errors.append("Full-budget reservation was split")
        if scope["eligible"] != 1 or ad["ad_source"] != "campaign" or ad["campaign_id"] != request["campaign_id"]:
            errors.append("Ineligible placement")
        if scope["max_spend_usd"] is not None and spend_by_scope[pair[0]] > Decimal(str(scope["max_spend_usd"])):
            errors.append("Shared scope cap exceeded")
        if limit:
            if limit["limit_id"] not in refs:
                errors.append("Missing ad limit citation")
            if limit["max_spend_usd"] is not None and amount > Decimal(str(limit["max_spend_usd"])):
                errors.append("Ad cap exceeded")
            if limit["remaining_capacity"] is not None:
                spend = sum(Decimal(str(x["delivery"]["spend_usd"])) for x in groups[pair])
                count = sum((x["outcome"] or {}).get("count") or 0 for x in groups[pair])
                if amount * count > spend * limit["remaining_capacity"]:
                    errors.append("Fulfillment capacity exceeded")
    balance = Decimal(str(row["unallocated_budget_usd"]))
    if balance < 0 or sum(spend_by_scope.values(), balance) != Decimal(request["budget_usd"]):
        errors.append("Budget reconciliation failed")
    if terms.get("offers"):
        from budget import assess_placements, blocked_reason, placement_cap
        from offers import choose
        budget = Decimal(request["budget_usd"])
        items = assess_placements(evidence["placements"], request, terms)
        caps = {(p["scope"]["region"], p["ad"]["ad_id"]): placement_cap(p, budget)
                for p in items if blocked_reason(p, request, terms, budget) is None}
        expected = {(p.region, p.ad_id): Decimal(str(p.amount))
                    for o in choose(terms["offers"], request, caps) for p in o.markets}
        actual = {(groups[k][0]["scope"]["region"], k[1]): v for k, v in amounts.items()}
        if expected != actual or len(amounts) != len(actual):
            errors.append("Allocation differs from best feasible whole offers")
    if terms["booking"] != "divisible" and len(booked) > 1:
        errors.append("Multiple exclusive bookings")

    for pair in groups.keys() & metrics.keys():
        group = groups[pair]
        primary, secondary = metrics[pair]["primary"], metrics[pair]["secondary"]
        if (primary["name"] != request["objective"] or secondary["name"] != request["secondary_metric"]
                or secondary["operator"] != request["secondary_operator"]
                or secondary["limit"] != float(request["secondary_limit_pct"])):
            errors.append("Metric contract differs from request")
        outcomes = [x["outcome"] for x in group]
        reviews = [x["secondary"] for x in group]
        if pair in booked:
            if primary["status"] != "confirmed" or secondary["meets_limit"] is not True:
                errors.append("Booking lacks confirmed evidence")
            for x in group:
                needed = {pair[0], x["delivery"]["delivery_id"]}
                needed.update(r["report_id"] for r in (x["outcome"], x["secondary"]) if r)
                if not needed <= refs:
                    errors.append("Missing funded evidence citation")
        if primary["status"] == "confirmed":
            if any(not r or r["event"] != request["success_event"] or r["count"] is None
                   or (r["settles_on"] or cutoff) > cutoff for r in outcomes):
                errors.append("Incorrect or unsettled primary report")
            else:
                count = sum(r["count"] for r in outcomes)
                spend = sum(Decimal(str(x["delivery"]["spend_usd"])) for x in group)
                expected = count
                if request["objective"] == "cost_per_outcome":
                    expected = spend / count if count else None
                elif request["objective"] == "net_value":
                    unit = terms["unit_contributions"].get(pair)
                    expected = count * (unit - Decimal(request["incentive_cost_usd"] or 0)) - spend if unit is not None else None
                if expected is None or primary["value"] != float(round(expected, 4)):
                    errors.append("Primary metric arithmetic differs")
                if pair in booked and count < terms["minimum_outcomes"]:
                    errors.append("Below minimum qualifying outcomes")
                if pair in booked and terms["booking"] != "divisible":
                    forecast = primary.get("booking_forecast", {})
                    projected = int(amounts[pair] * count / spend) if spend > 0 else 0
                    if forecast.get("qualifying_outcomes") != projected or projected <= 0:
                        errors.append("Whole booking forecast differs")
                    if request["objective"] == "net_value" and unit is not None:
                        net = projected * (unit - Decimal(request["incentive_cost_usd"] or 0)) - amounts[pair]
                        if forecast.get("net_value_usd") != float(net) or net <= 0:
                            errors.append("Net booking forecast differs or is nonpositive")
        if secondary["status"] == "confirmed":
            if any(not r or r["metric"] != request["secondary_metric"] or r["numerator"] is None
                   or not r["denominator"] or (r["settles_on"] or cutoff) > cutoff for r in reviews):
                errors.append("Incorrect or unsettled secondary report")
            else:
                rate = Decimal(100 * sum(r["numerator"] for r in reviews)) / sum(r["denominator"] for r in reviews)
                threshold = Decimal(request["secondary_limit_pct"])
                gap = rate - threshold if request["secondary_operator"] == "<=" else threshold - rate
                if secondary["value"] != float(round(rate, 4)) or secondary["meets_limit"] != (gap <= 0):
                    errors.append("Secondary arithmetic or threshold differs")
                if secondary["guardrail_gap_pp"] != float(round(max(0, gap), 4)):
                    errors.append("Guardrail gap differs")
                relative = float(round(100 * max(Decimal(0), gap) / rate, 4)) if rate else None
                if secondary["relative_change_pct"] != relative:
                    errors.append("Relative guardrail change differs")
        elif secondary["meets_limit"] is not None:
            errors.append("Unsettled guardrail treated as definitive")

    analyzed = set()
    slots = {slot.name: slot for slot in terms.get("slots", [])}
    for test in row["comparisons_json"]:
        if len(test["arms"]) < 2 or not test["held_fixed"] or not test["varied"]:
            errors.append("Incomplete A/B design")
        if test["status"] == "analyzed":
            cid = test["comparison_id"]
            analyzed.add(cid)
            if cid not in refs or set(test["arms"]) != arms.get(cid) or not test.get("finding"):
                errors.append("Comparison arms or source mismatch")
        elif test["status"] != "proposed" or not test.get("decision_rule") or test["comparison_id"] is not None:
            errors.append("Invalid proposed comparison")
        elif len(set(test["arms"])) < 2:
            errors.append("Proposed arms are identical")
        if "estimated_cost_usd" in test:
            cost = Decimal(str(test["estimated_cost_usd"]))
            slot = slots.get(test.get("slot"))
            if slot:
                media = 2 * Decimal(str(slot.price_per_arm)) if slot.price_per_arm is not None else Decimal(str(slot.total_media_price or 0))
                if cost != media + Decimal(str(slot.setup_fee)):
                    errors.append("Experiment cost differs from quoted terms")
            if test["fits_budget"] != (cost <= balance) or Decimal(str(test["available_for_test_usd"])) != balance:
                errors.append("Test budget check differs")
    if analyzed != {cid for cid, ids in arms.items() if len(ids) >= 2}:
        errors.append("Published comparison coverage differs")
    if (terms.get("propose_test") or slots) and not any(t["status"] == "proposed" for t in row["comparisons_json"]):
        errors.append("Requested experiment missing")
    for creative in row["creative_recommendations_json"]:
        if creative["source_id"] not in refs or not creative["reference"]:
            errors.append("Uncited creative recommendation")
    errors.extend(check_claims(row))
    errors.extend(text_approval_errors(row, evidence["placements"]))
    need = terms.get("need", {})
    creative_rows = row["creative_recommendations_json"]
    if need.get("creative") and not creative_rows:
        errors.append("Requested creative missing")
    for (scope, aid) in booked:
        if terms.get("clearance") and not terms["clearance"].get(aid, {}).get("approved"):
            errors.append("Booking lacks visual clearance")
    if need.get("segment"):
        supported = False
        for item in evidence["placements"]:
            aid = item["ad"]["ad_id"]
            if booked and (item["scope"]["scope_id"], aid) not in booked:
                continue
            for segment in item["segments"]:
                stamp = f"{segment['segment_start_ms']/1000:g}s to {segment['segment_end_ms']/1000:g}s,"
                if any(c["ad_variant_id"] == aid and c["source_id"] == segment["segment_report_id"]
                       and c["reference"].startswith(stamp) for c in creative_rows):
                    supported = True
        if not supported:
            errors.append("Missing matching timestamped segment")
    return list(dict.fromkeys(errors))
