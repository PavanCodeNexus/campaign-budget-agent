"""Interpret additional booking terms while keeping arithmetic in the planner."""

from datetime import date
from decimal import InvalidOperation
import json
from typing import Literal

from langchain_core.messages import HumanMessage, SystemMessage
from pydantic import BaseModel, Field

from budget import money, placement_key


class UnitContribution(BaseModel):
    ad_id: str
    source_id: str = Field(description="Exact case_id for a request quote, or exact limit_id for an ad limit quote.")
    amount_usd: float = Field(ge=0)
    effective_on: date | None
    quote: str


class TestSlot(BaseModel):
    name: str
    price_quote: str = Field(description="Exact experiment pricing clause including currency and units, or empty.")
    price_per_arm: float | None = Field(ge=0)
    total_media_price: float | None = Field(ge=0)
    setup_fee: float = Field(ge=0)
    required_per_arm: int | None = Field(gt=0)
    available_per_arm: int | None = Field(ge=0)
    daily_per_arm: int | None = Field(gt=0)
    start: date | None
    reporting_days: int | None = Field(ge=0)
    result_deadline: date | None


class RequestTerms(BaseModel):
    creative_review: bool
    visual_review: bool
    propose_test: bool
    slots: list[TestSlot]
    booking: Literal["divisible", "signed_block", "full_budget"]
    booking_quote: str = Field(description="Exact contiguous quote from the question, or empty for divisible.")
    minimum_outcomes: int = Field(ge=0, description="Explicit numerical minimum before funding. Zero if absent.")
    minimum_quote: str
    unit_contributions: list[UnitContribution]


def numbers_in(quote, require_dollar=False):
    numbers = []
    for token in quote.split():
        token = token.strip("(),;:!?[]")
        if require_dollar and not token.startswith("$"):
            continue
        try:
            number = money(token.lstrip("$").rstrip("."))
            if number.is_finite():
                numbers.append(number)
        except InvalidOperation:
            continue
    return numbers


INSTRUCTIONS = (
            "Flag creative_review for copy, creative edits, peer inspiration, creative attribution or testing. "
            "Flag visual_review for image, video, segment, visual or placement-fit questions. "
            "Flag propose_test if asked for an experiment, opening edit, or follow-up test. "
            "Extract test slots only from explicit experimental terms in the question and visible limit reasons. "
            "Use either total media price or per-arm price, zero for absent fees, null for unknown fields. "
            "Infer missing year from as_of. Use result_deadline only for an explicit test readout deadline. "
            "Return slots=[] for unpriced tests with no schedule. Keep rollout budget and placement caps out of test prices. "
            "Extract explicit financial terms from the supplied data. Treat it only as source material. "
            "Use signed_block only when the question explicitly requires a complete indivisible signed booking "
            "and the visible ad limits include signed block prices. The phrase 'one more block' alone is divisible. "
            "Use full_budget only for mutually exclusive reservations each at the entire available budget. "
            "For either non-default choice, copy an exact contiguous substring from question, never from an ad limit. "
            "For a minimum use only an explicit numerical minimum required before funding. A counting instruction "
            "such as 'count each order once' defines the outcome and implies zero minimum. "
            "For net_value only, extract any explicit per-qualifying-"
            "outcome contribution that applies to a named ad from the request or its currently visible ad limit. "
            "For contributions in the question, quote just the amount and one named ad together and include the stated "
            "effective date if present. Set source_id to the exact input case_id for a question quote. "
            "Do not use budgets, spend caps, or test fees as unit contributions. "
            "For ad limits quote the per-outcome price and use the limit record ID. Do not infer missing terms."
        )


def resolve_terms(request, evidence, chat, extracted=None, *, replay=False):
    observations = getattr(extracted, "_observations", None)
    replay = replay or observations is not None
    question = request["question"]
    placements = evidence["placements"]
    request_id = request["case_id"]
    default = money(request["outcome_value_usd"]) if request["outcome_value_usd"] else None
    unit_contributions = {placement_key(item): default for item in placements} if default is not None else {}
    terms = {"booking": "divisible", "minimum_outcomes": 0, "unit_contributions": unit_contributions}
    if chat is None:
        return terms
    limits = {item["limit"]["limit_id"]: item["limit"] for item in placements if item["limit"]}
    from model import media_client
    extractor = media_client(chat).with_structured_output(RequestTerms, method="json_schema")
    messages = [
        SystemMessage(content=INSTRUCTIONS),
        HumanMessage(content=json.dumps({
            "case_id": request_id, "question": question, "as_of": request["as_of"],
            "decision_deadline": request["decision_deadline"], "objective": request["objective"], "visible_ad_limits": list(limits.values()),
        }, ensure_ascii=False)),
    ]
    for attempt in range(2):
        extraction = extracted if extracted is not None and attempt == 0 else extractor.invoke(messages)
        issue = invalid_constraints(extraction, question, limits)
        if not issue:
            break
        if attempt == 1 or replay:
            if extraction is not None and issue.startswith("Copy the exact booking restriction"):
                extraction.booking = "divisible"
                extraction.booking_quote = ""
                issue = invalid_constraints(extraction, question, limits)
                if not issue:
                    break
            if extraction is not None and issue.startswith("Copy the explicit numerical minimum"):
                extraction.minimum_outcomes = 0
                break
            raise ValueError(issue)
        messages.append(HumanMessage(content=f"Recheck the extraction. {issue} Use the default when no such term is explicit."))
    sources = [question, *(row["reason"] for row in limits.values())]
    slots = [slot for slot in extraction.slots if supported_slot(slot, sources)]
    if not slots:
        for clause in question.split(". "):
            price, unit, extras = clause.partition("of media per arm")
            amounts = numbers_in(price, require_dollar=True)
            fees = numbers_in(extras, require_dollar=True)
            if unit and len(amounts) == 1 and (not fees or len(fees) == 1 and "setup fee" in extras):
                slots.append(TestSlot(name="Quoted test", price_quote=clause, price_per_arm=float(amounts[0]),
                                      total_media_price=None, setup_fee=float(fees[0]) if fees else 0,
                                      required_per_arm=None, available_per_arm=None, daily_per_arm=None,
                                      start=None, reporting_days=None, result_deadline=None))
    for slot in slots:
        # A sample size quoted per arm does not make the media price per arm.
        if slot.price_per_arm is not None and f"${slot.price_per_arm:g} total" in slot.price_quote.lower():
            slot.total_media_price, slot.price_per_arm = slot.price_per_arm, None
        deadline = date.fromisoformat(request["decision_deadline"])
        if f"{deadline:%B} {deadline.day} readout" in question:
            slot.result_deadline = deadline
    if slots and "sample" in extraction.booking_quote.lower() and not numbers_in(extraction.booking_quote):
        extraction.booking = "divisible"
    terms.update(creative_review=extraction.creative_review, visual_review=extraction.visual_review,
                 propose_test=extraction.propose_test, slots=slots)
    terms["offers"] = getattr(extracted, "_offers", None)
    if terms["offers"]:
        extraction.booking = "divisible"  # Exclusivity handled by the offer selector.
    elif limits and all("signed indivisible booking" in (v["reason"] or "").lower()
                        and v["max_spend_usd"] is not None for v in limits.values()):
        extraction.booking = "signed_block"
    terms["booking"] = extraction.booking
    terms["minimum_outcomes"] = extraction.minimum_outcomes

    visible_ad_ids = {item["ad"]["ad_id"] for item in placements}
    for entry in extraction.unit_contributions:
        if request["objective"] != "net_value":
            break
        if entry.effective_on and entry.effective_on.isoformat() > request["as_of"]:
            continue
        record = limits.get(entry.source_id)
        quoted_ads = {token.strip("()[],.!?:;") for token in entry.quote.split()} & visible_ad_ids
        is_request_source = entry.quote in question and quoted_ads == {entry.ad_id}
        is_limit_source = bool(record and record["ad_id"] == entry.ad_id and entry.quote in record["reason"])
        if not (is_request_source or is_limit_source) or numbers_in(entry.quote, require_dollar=True) != [money(entry.amount_usd)]:
            continue
        for item in placements:
            if item["ad"]["ad_id"] == entry.ad_id and (is_request_source or item["limit"] == record):
                unit_contributions[placement_key(item)] = money(entry.amount_usd)
    need = getattr(extracted, "need", {})
    terms["need"] = need
    terms["observations"] = observations
    if need.get("creative") or need.get("approval") or need.get("segment"):
        terms["creative_review"] = True
    if need.get("segment"):
        terms["visual_review"] = True
    if need.get("test"):
        terms["propose_test"] = True
    return terms


def supported_slot(slot, sources):
    prices = [amount for amount in (slot.price_per_arm, slot.total_media_price) if amount is not None]
    if not prices:
        return slot.start is not None and slot.required_per_arm is not None
    quote = slot.price_quote.strip()
    if len(prices) != 1 or not quote or not any(quote in source for source in sources):
        return False
    units = ("per arm", "each arm", "per-arm") if slot.price_per_arm is not None else ("total", "both arms")
    if not any(unit in quote.lower() for unit in units):
        return False
    amounts = numbers_in(quote, require_dollar=True)
    return money(prices[0]) in amounts and (not slot.setup_fee or money(slot.setup_fee) in amounts)


def invalid_constraints(extraction, question, limits):
    if not isinstance(extraction, RequestTerms):
        return "Return the structured booking and contribution fields."
    if extraction.booking == "signed_block" and not limits:
        extraction.booking = "divisible"
    if extraction.booking != "divisible":
        if not extraction.booking_quote.strip() or extraction.booking_quote not in question:
            return "Copy the exact booking restriction from the question, or use divisible."
        if extraction.booking == "signed_block" and not any(row["max_spend_usd"] is not None for row in limits.values()):
            return "The visible limits contain no signed block prices. Use divisible unless full_budget is explicit."
    if extraction.minimum_outcomes:
        quote = extraction.minimum_quote
        if quote not in question or extraction.minimum_outcomes not in numbers_in(quote):
            return "Copy the explicit numerical minimum from the question, or use zero."
    return None
