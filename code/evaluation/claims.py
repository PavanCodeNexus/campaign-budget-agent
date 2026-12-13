"""Cross-check generated statements against the final row, without choosing winners."""
import re

AD = re.compile(r"\bad_\d+\b", re.I)
BREACH = re.compile(r"\b(?:exceed(?:s|ed|ing)?|breach(?:es|ed|ing)?|violat(?:e|es|ed|ing)|above|over)\b"
                    r"[^,;!?]{0,50}?\b(?:cap|ceiling|limit|guardrail)\b"
                    r"|\b(?:cap|ceiling|limit|guardrail)\s+(?:was|is|has been)\s+(?:exceeded|breached)\b", re.I)
PRIORITY = re.compile(r"\bprioriti[sz](?:e|es|ed|ing)\b", re.I)


PLACEMENT_FAILURE = re.compile(
    r"\b(?:violat(?:es?|ed|ing|ion of)|breach(?:es|ed|ing)?|fails? to meet|does not (?:meet|comply with|satisfy)|"
    r"doesn't meet|conflicts? with)\b[^.!?;]{0,70}\b(?:placement|requirement|rule|mandatory|restriction|policy|specification|presentation|approval|criteria|condition|guardrail)\b"
    r"|\b(?:visual approval not verified|text compliance not (?:verified|met)|placement requirement not met)\b"
    r"|\b(?:copy|creative|image|visual|video|artwork|ad_\d+)\b[^.!?;]{0,45}\b(?:non[- ]?compliant|not approved|prohibited|disallowed)\b"
    r"|\b(?:copy|artwork|image|video|visual|creative) (?:lacks|is missing) (?:the )?(?:mandatory|required)\b"
    r"|\bplacement (?:rule|requirement|policy) (?:is |was )?violated\b", re.I)
REJECT = re.compile(r"\b(?:hold|held|reject(?:ed)?|ineligible|excluded|disqualified|not eligible|not funded|not verified|not met|"
                    r"not approved|does not meet|does not comply|violat(?:es?|ed|ing|ion)|fails?|failed|breaches|exceeds)\b", re.I)
CONDITION = re.compile(
    r"\b(?:must|required to|mandatory edit|requires? (?:an? )?edit|hold until|withhold until|only (?:after|if|once)|"
    r"before (?:funding|launch|rollout|spending|booking|running|publication)|do not (?:fund|run|launch) until)\b", re.I)


def attributed(text, target):
    owner = target
    for clause in re.split(r"(?<=[.!?;])\s+|\b(?:whereas|while|but)\b|,\s+(?=ad_\d+)", text, flags=re.I):
        named = AD.search(clause)
        if named:
            owner = named.group().lower()
        elif not clause.lower().startswith("reason:"):
            owner = target
        yield owner, clause


def placement_claims(c, funded, rationale):
    target = c.get("ad_variant_id")
    if not target:
        return []
    errors = []
    violation = conditional = False
    for field in ("reason", "reference", "proposed_change", "element", "rationale"):
        for owner, clause in attributed(rationale if field == "rationale" else c.get(field, ""), target):
            if owner != target:
                if field == "reason" and REJECT.search(clause):
                    errors.append("Creative reason includes rejection of another ad")
                continue
            if field != "rationale":
                for match in PLACEMENT_FAILURE.finditer(clause):
                    if not re.search(r"\b(?:not|never|without|avoid|avoids|no)\s+$", clause[:match.start()], re.I):
                        violation = True
            if field in ("proposed_change", "reason", "rationale") and CONDITION.search(clause):
                if re.search(r"\b(?:edit|change|remove|replace|revise|fix|correct|hold|withhold|wait|defer|pause|"
                             r"do not (?:fund|run|launch)|only (?:after|if|once))\b", clause, re.I):
                    conditional = True
    if target in funded and violation and not conditional:
        errors.append("Funded creative violates placement without required edit or hold")
    return list(dict.fromkeys(errors))


def text_approval_errors(row, placements):
    text_ads = {p["ad"]["ad_id"] for p in placements if not p["ad"].get("media_path")}
    for owner, clause in attributed(row["rationale"], None):
        if owner in text_ads and "visual approval not verified" in clause.lower():
            return ["Visual approval wording for text-only ad"]
    for c in row["creative_recommendations_json"]:
        for owner, clause in attributed(c["reason"], c.get("ad_variant_id")):
            if owner in text_ads and "visual approval not verified" in clause.lower():
                return ["Visual approval wording for text-only ad"]
    return []


def check_claims(row):
    errors = []
    funded = {x["ad_variant_id"] for x in row["allocations_json"] if x["allocation_usd"] > 0}
    metrics = row["decision_metrics_json"]
    for c in row["creative_recommendations_json"]:
        errors.extend(placement_claims(c, funded, row.get("rationale", "")))
        text = ". ".join(c.get(k, "") for k in ("element", "proposed_change", "reason"))
        for sentence in re.split(r"(?<=[.!?;])\s+|\b(?:whereas|while|but)\b", text, flags=re.I):
            for match in BREACH.finditer(sentence):
                before = sentence[:match.start()]
                if re.search(r"\b(?:never|not|doesn't|didn't|wouldn't|without)\s+$", before, re.I):
                    continue
                names = AD.findall(before)
                name = names[-1].lower() if names else c.get("ad_variant_id")
                relevant = [m for m in metrics if m["ad_variant_id"] == name]
                scoped = [m for m in relevant if m["scope"]["scope_id"] in sentence]
                if not (scoped or relevant) or any(m["secondary"]["meets_limit"] is not False
                                                  for m in (scoped or relevant)):
                    errors.append("Unsubstantiated creative cap breach")
            for match in PRIORITY.finditer(sentence):
                if re.search(r"\b(?:not|never|don't)\s+$", sentence[:match.start()], re.I):
                    continue
                tail = sentence[match.end():].strip()
                named = AD.search(tail.split(" over ")[0])
                if not named and re.match(r"(?:the )?(segment|scene|frame|opening|cue|image|shot|test|copy|display)\b", tail, re.I):
                    continue
                name = named.group().lower() if named else c.get("ad_variant_id")
                if name not in funded:
                    errors.append("Creative priority conflicts with allocation")
    return errors
