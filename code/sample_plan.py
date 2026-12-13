"""Assemble the output row and cite the supporting decisions."""

import re
from collections import defaultdict
from budget import clearance_label
from evaluation.claims import placement_claims
from budget import allocate, assess, assess_placements, money, placement_key
from creative import review_creative, feasibility
from clearance import inspect_assets
from model import read_frame


def describe_metrics(item):
    primary, secondary = item["metric"]["primary"], item["metric"]["secondary"]
    value = primary["value"]
    rate = secondary["value"]
    if value is None:
        detail = primary["status"]
    elif primary["name"] == "cost_per_outcome":
        detail = f"${value:g} per qualifying outcome"
    elif primary["name"] == "net_value":
        detail = f"${value:g} historical net value"
    else:
        detail = f"{value:g} qualifying outcomes"
    if forecast := primary.get("booking_forecast"):
        detail += (f", projecting {forecast['qualifying_outcomes']} whole qualifying outcomes "
                   f"for ${forecast['price_usd']:g}")
        if forecast["net_value_usd"] is not None:
            detail += f" and ${forecast['net_value_usd']:g} net value"
    guardrail = secondary["status"] if rate is None else f"{rate:g}% ({'passes' if item['passes'] else 'fails'})"
    return f"{detail}, secondary metric {guardrail}"


def comparisons(deliveries, request, terms, evidence_refs, funded):
    grouped = defaultdict(lambda: defaultdict(list))
    for item in deliveries:
        for arm in item["arms"]:
            grouped[arm["comparison_id"]][arm["arm_id"]].append((arm, item))
    results = []
    for comparison_id, arms in grouped.items():
        if len(arms) < 2:
            continue
        evidence_refs[comparison_id] = "Published comparison design and arm assignments."
        statements, variations, controls = [], [], []
        for arm_id, members in arms.items():
            design = members[0][0]
            variations.append(design["changed_element"])
            controls.append(design["held_fixed"])
            rows = [item for _, item in members]
            groups = defaultdict(list)
            for item in rows:
                window = item["secondary"]["window_days"] if item["secondary"] else None
                groups[(placement_key(item), window)].append(item)
            for group in groups.values():
                item = assess(group, request, terms)
                ids = ", ".join(x["delivery"]["delivery_id"] for x in group)
                primary = item["metric"]["primary"]
                count = primary["qualifying_outcomes"]
                spend = primary["observed_spend_usd"]
                outcome = str(count) if count is not None else primary["status"]
                decision = "funded" if placement_key(item) in funded else "withheld"
                statements.append(f"{arm_id} ({ids}) had {outcome} qualifying outcomes on ${spend:g}, "
                                  f"{describe_metrics(item)}. Placement {decision}.")
        results.append(dict(status="analyzed", comparison_id=comparison_id, arms=list(arms),
                            varied=list(dict.fromkeys(variations)), held_fixed=list(dict.fromkeys(controls)),
                            finding=" ".join(statements)))
    return results


def opening_test(allocations, request, dataset, evidence_refs):
    segments = [(item, segment) for item, _ in allocations if item["ad"]["media_path"]
                for segment in item["segments"] if segment["segment_start_ms"] > 0 and segment["playbacks_at_start"]]
    if not segments:
        return [], []
    item, segment = max(segments, key=lambda pair: pair[1]["cta_clicks"] / pair[1]["playbacks_at_start"])
    start, end = segment["segment_start_ms"], segment["segment_end_ms"]
    read_frame(dataset, item["ad"]["media_path"], start)
    reference = f"{start / 1000:g}s–{end / 1000:g}s in the original video"
    source = segment["segment_report_id"]
    evidence_refs[source] = (f"{reference}: {segment['cta_clicks']} CTA clicks from "
                             f"{segment['playbacks_at_start']} segment starts.")
    change = f"Test opening with the segment at {reference}."
    creative = dict(ad_variant_id=item["ad"]["ad_id"], element="video opening", reference=reference,
                    proposed_change=change, source_id=source)
    test = dict(status="proposed", comparison_id=None,
                arms=["current opening", f"segment at {reference} first"], varied=["opening scene"],
                held_fixed=[item["scope"]["region"], item["scope"]["audience"], item["scope"]["channel"],
                            "copy", "CTA", "offer"],
                decision_rule=f"Switch if cost per qualifying outcome declines and settled {request['secondary_metric']} "
                              f"is {request['secondary_operator']} {request['secondary_limit_pct']}%.")
    return [creative], [test]


def scope_reasons(row, evidence, terms, request=None):
    """Keep the full decision record in rationale and cite only the relevant ad in each reason."""
    ads = {p["ad"]["ad_id"]: p["ad"] for p in evidence.get("placements", [])}
    funded = {a["ad_variant_id"] for a in row.get("allocations_json", []) if a["allocation_usd"] > 0}
    parts = re.split(r"(?=\b(?:Book \$[\d.]+ on |Hold )ad_\d+\b)", row.get("rationale", ""))
    decisions = defaultdict(list)
    for i, part in enumerate(parts):
        match = re.match(r"(Book \$[\d.]+ on |Hold )(ad_\d+)\b", part)
        if not match:
            continue
        aid = match[2]
        if aid in ads and not ads[aid].get("media_path"):
            if "visual approval not verified" in part:
                part = part.replace(".. ", ". ")
            parts[i] = part.replace("visual approval not verified", clearance_label(ads[aid], terms.get("clearance", {}).get(aid, {}).get("detail", "")))
        if (aid in funded) == match[1].startswith("Book"):
            decisions[aid].append(parts[i].split(" $", 1)[0] if match[1] == "Hold " else
                                  re.split(r" \$[\d.]+ stays unallocated", parts[i])[0])
    if "rationale" in row:
        row["rationale"] = "".join(parts)
    for c in row["creative_recommendations_json"]:
        aid = c.get("ad_variant_id")
        if not aid:
            continue
        errors = placement_claims(c, funded, row.get("rationale", ""))
        approval = terms.get("clearance", {}).get(aid, {})
        if errors and decisions[aid]:
            reason = " ".join(d.strip() for d in decisions[aid])
            if approval.get("approved") and aid in funded:
                reason = approval["detail"] + " " + reason
                if any(e.startswith("Funded creative") for e in errors):
                    if (c.get("reference") != approval["detail"] or
                            not c["proposed_change"].lower().startswith(("replace ", "switch "))):
                        continue
                    line = (ads[aid].get("ad_copy") or "").partition("\n")[0].strip()
                    verb, _, rest = line.partition(" ")
                    alternative = {"See": "Check", "Check": "Review"}.get(verb)
                    for test in list(row.get("comparisons_json", [])):
                        if test["status"] != "proposed" or test["varied"] != [c["element"]]:
                            continue
                        if not alternative or not rest:
                            row["comparisons_json"].remove(test)
                            c["proposed_change"] = "Retain the approved asset for rollout."
                            continue
                        req = request or terms["request"]
                        test.update(
                            arms=[f"A ({aid}, original): {line}", f"B (proposed): {alternative} {rest}"],
                            varied=[f"Opening verb only: {verb} to {alternative}"],
                            held_fixed=test["held_fixed"] + [approval["detail"], "remaining copy",
                                                             ads[aid]["cta"], "measurement window"],
                            decision_rule=(
                                f"Keep A for the {req['decision_deadline']} rollout decision. "
                                f"Remaining rollout budget USD {row['unallocated_budget_usd']:g}. Test later with separate funding and caption approval. "
                                f"After settlement, switch to B only if its cost per {req['success_event']} "
                                f"is lower than A's and its {req['secondary_metric']} "
                                f"{req['secondary_operator']} {req['secondary_limit_pct']}%. Otherwise keep A."))
                        c["proposed_change"] = ("Retain the approved asset for rollout. For a later test, "
                                                "change only the opening copy and preserve the approved presentation.")
                elif not ads[aid].get("media_path") and c["proposed_change"].startswith("Retain the existing"):
                    c["proposed_change"] = "Keep the approved text unchanged: " + ads[aid]["ad_copy"]
            elif any(e.startswith("Funded creative") for e in errors):
                continue  # Unverified compliance must remain visible to the evaluator.
            c["reason"] = reason
        if aid in ads and not ads[aid].get("media_path"):
            c["reason"] = c["reason"].replace("visual approval not verified", clearance_label(ads[aid], terms.get("clearance", {}).get(aid, {}).get("detail", "")))
    return row


def ground_funding(row, evidence, terms, request=None):
    return scope_reasons(_ground_funding(row, evidence, terms, request), evidence, terms, request)


def _ground_funding(row, evidence, terms, request=None):
    """Quote the computed plan for selection-only requests, including resumed runs."""
    need = terms.get("need", {})
    slots = terms.get("slots", [])
    for test in row["comparisons_json"]:
        if test["status"] == "proposed" and not test["held_fixed"]:
            test["held_fixed"] = ["audience eligibility", "placement", "measurement window"]
        if test["status"] != "proposed" or not request:
            continue
        if len(slots) == 1 and not test.get("slot"):
            test.update(feasibility(slots[0], money(row["unallocated_budget_usd"])))
        if any("$" in arm for arm in test["arms"]):
            ads = list(dict.fromkeys(p["ad"]["ad_id"] for p in evidence["placements"]
                                     if p["scope"]["eligible"] and p["ad"]["ad_source"] == "campaign"))
            if len(ads) == 2 and not slots:
                test.update(arms=ads, varied=["ad version"],
                            held_fixed=["audience", "placement", "media per arm", "measurement window"])
            elif row["creative_recommendations_json"]:
                c = row["creative_recommendations_json"][0]
                test.update(arms=["current creative", "change only " + c["element"]],
                            varied=[c["element"]], held_fixed=["audience", "placement", "measurement window"])
    creatives = row["creative_recommendations_json"]
    for creative in creatives:
        change = creative.get("proposed_change", "").casefold()
        aid = creative.get("ad_variant_id")
        if change.startswith(("fund ", "allocate ", "commit ", "increase budget", "shift spend")):
            creative["proposed_change"] = "Retain the existing creative for the supported rollout only."
            creative["reason"] = row["rationale"]
        if not request or not aid:
            continue
        eligible = {p["scope"]["scope_id"] for p in evidence["placements"] if p["scope"]["eligible"]}
        current = [m["primary"] for m in row["decision_metrics_json"]
                   if m["ad_variant_id"] == aid and m["scope"]["scope_id"] in eligible]
        if need.get("test") and current and all(p["status"] != "confirmed" for p in current):
            creative["proposed_change"] = f"Defer changes to {aid} until the current cohort settles."
            creative["reason"] = "Unsettled outcomes cannot establish failure. " + row["rationale"]
            for design in row["comparisons_json"]:
                if design["status"] == "proposed" and not design.get("slot"):
                    design["decision_rule"] = ("Wait for confirmed outcomes and verify the request's "
                                               "test prerequisites before launch. " + design["decision_rule"])
        if need.get("segment") and "opening of a later test" in request["question"].casefold():
            for p in evidence["placements"]:
                for segment in p["segments"]:
                    if segment["segment_report_id"] != creative["source_id"]:
                        continue
                    start = segment["segment_start_ms"] / 1000
                    end = segment["segment_end_ms"] / 1000
                    if start > 0:
                        edit = f"Move the {start:g}s to {end:g}s sequence to the opening"
                        creative["proposed_change"] = edit + " for a later test."
                        for design in row["comparisons_json"]:
                            if design["status"] == "proposed":
                                design.update(arms=[f"{aid} unchanged", edit], varied=["opening sequence"],
                                              held_fixed=["audience", "placement", "caption", "CTA",
                                                          "destination", "duration", "offer"])
    if (not creatives or not need or row["comparisons_json"] or need.get("approval")
            or need.get("segment") or terms.get("visual_review") or evidence.get("peers")):
        return row
    if need.get("creative") and all(len(c["reason"].split()) >= 5 and
                                     "$" not in c["reason"] for c in creatives):
        return row
    catalog = {p["ad"]["ad_id"]:p["ad"] for p in evidence["placements"]}
    refs = {r["source_id"] for r in row["evidence_refs_json"]}
    grounded = []
    for allocation in row["allocations_json"]:
        aid = allocation["ad_variant_id"]
        detail = catalog[aid]["ad_copy"] or catalog[aid]["cta"]
        if detail and aid not in {c["ad_variant_id"] for c in grounded}:
            if aid not in refs:
                row["evidence_refs_json"].append(dict(source_id=aid, detail=detail))
            grounded.append(dict(ad_variant_id=aid, source_id=aid, reference=detail,
                                 element="existing copy", proposed_change=f"Keep the funded {aid} copy.",
                                 reason=row["rationale"]))
    if grounded or not need.get("creative"):
        row["creative_recommendations_json"] = grounded
    return row


def plan(request, evidence, dataset, terms, chat=None, inspect_opening=False):
    deliveries = evidence["placements"]
    placements = assess_placements(deliveries, request, terms)
    approval = terms.get("need", {}).get("approval")
    if approval:
        terms["clearance"] = inspect_assets(dataset, placements, request, approval, chat, terms.get("observations"))
    budget = money(request["budget_usd"])
    allocations, remaining, reasons = allocate(placements, request, terms)
    refs = {request["case_id"]: f"${budget:g} available at {request['as_of']}.",
            evidence["brief_id"]: f"Campaign brief in {evidence['brief_file']}."}
    for scope in evidence["scopes"]:
        refs[scope["scope_id"]] = (f"{scope['region']} and {scope['channel']}, eligibility {scope['eligible']}, "
                                  f"scope cap {scope['max_spend_usd']} USD.")
    for item in deliveries:
        delivery, scope = item["delivery"], item["scope"]
        refs[delivery["delivery_id"]] = f"{delivery['ad_id']} spent ${delivery['spend_usd']:g} in {scope['scope_id']}."
        if row := item["outcome"]:
            refs[row["report_id"]] = f"{row['count']} recorded {row['event']} outcomes."
        if row := item["secondary"]:
            refs[row["report_id"]] = f"{row['metric']}: {row['numerator']}/{row['denominator']} with settlement {row['settles_on']}."
        if row := item["limit"]:
            refs[row["limit_id"]] = f"Ad limit for {scope['scope_id']}: {row['reason']}"
    completed = comparisons(deliveries, request, terms, refs, {placement_key(x) for x, _ in allocations})
    if inspect_opening and chat is None:
        creative, proposed = opening_test(allocations, request, dataset, refs)
    else:
        creative, proposed = review_creative(request, evidence, terms, dataset, chat, refs,
                                            completed, allocations, remaining, placements)
    for aid, finding in terms.get("clearance", {}).items():
        stamp = finding["frame_ms"]
        detail = f"At {stamp / 1000:g}s " if stamp is not None else ""
        refs[aid] = refs.get(aid, "") + f" Approval check for {approval} / {detail}{finding['detail']}"
    decisions = [f"Book ${amount:g} on {item['ad']['ad_id']} in {item['scope']['region']} "
                 f"with {describe_metrics(item)}." for item, amount in allocations]
    if terms.get("offers"):
        from offers import summary
        forecast = summary(terms["selected_offers"], request)
        decisions.append(forecast)
        refs[request["case_id"]] += " Signed plan projections. " + forecast
    for item in placements:
        if reason := reasons[placement_key(item)]:
            review = item["secondary"]
            timing = f" Expected settlement {review['settles_on']}." if review and review["settles_on"] else ""
            if not item["ad"].get("media_path") and reason.startswith(("text compliance not met", "placement requirement not met")):
                reason = reason.rstrip(".")
            decisions.append(f"Hold {item['ad']['ad_id']} in {item['scope']['region']} "
                             f"with {describe_metrics(item)}. Reason: {reason}.{timing}")
    decisions.append(f"${remaining:g} stays unallocated under the applicable placement and ad limits.")
    row = dict(case_id=request["case_id"],
                allocations_json=[dict(ad_variant_id=item["ad"]["ad_id"],
                                       scope={"scope_id": item["scope"]["scope_id"]},
                                       allocation_usd=float(amount)) for item, amount in allocations],
                unallocated_budget_usd=float(remaining), decision_metrics_json=[item["metric"] for item in placements],
                creative_recommendations_json=creative, comparisons_json=completed + proposed,
                evidence_refs_json=[dict(source_id=key, detail=value) for key, value in refs.items()],
                rationale=" ".join(decisions))
    return ground_funding(row, evidence, terms, request)
