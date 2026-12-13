"""Cross-check generated statements against the final row, without choosing winners."""
import re

AD = re.compile(r"\bad_\d+\b", re.I)
BREACH = re.compile(r"\b(?:exceed(?:s|ed|ing)?|breach(?:es|ed|ing)?|violat(?:e|es|ed|ing)|above|over)\b"
                    r"[^,;!?]{0,50}?\b(?:cap|ceiling|limit|guardrail)\b"
                    r"|\b(?:cap|ceiling|limit|guardrail)\s+(?:was|is|has been)\s+(?:exceeded|breached)\b", re.I)
PRIORITY = re.compile(r"\bprioriti[sz](?:e|es|ed|ing)\b", re.I)


def check_claims(row):
    errors = []
    funded = {x["ad_variant_id"] for x in row["allocations_json"] if x["allocation_usd"] > 0}
    metrics = row["decision_metrics_json"]
    for c in row["creative_recommendations_json"]:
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
