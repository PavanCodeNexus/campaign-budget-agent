"""Select compatible indivisible offers using client-supplied projections."""
import re
from decimal import Decimal
from itertools import combinations
from collections import defaultdict
from langchain_core.messages import SystemMessage, HumanMessage
from pydantic import BaseModel, Field


class Market(BaseModel):
    region: str
    ad_id: str
    amount: float = Field(gt=0)
    outcomes: int = Field(ge=0)
    numerator: int = Field(ge=0)
    denominator: int = Field(gt=0)


class Offer(BaseModel):
    name: str
    quote: str
    markets: list[Market]


class Offers(BaseModel):
    market_limit: float | None
    options: list[Offer]


def extract_offers(chat, request):
    question = request["question"]
    parsed = chat.with_structured_output(Offers, method="json_schema").invoke([
        SystemMessage(content="Extract every distinct non-proratable offer. Quote the exact entire price and projection "
                      "text of each offer starting at the word spend without the label and any following forecast sentence. Keep a bundle as "
                      "one offer with multiple markets. Numerator is projected adverse events and denominator is "
                      "projected exposures for that region. Use null for market_limit unless an additional per-market "
                      "percentage cap is explicitly stated. Do not infer a market cap from the account limit."),
        HumanMessage(content=question)])
    if not parsed.options or len(parsed.options) > 12:
        raise ValueError("Invalid option count")
    if parsed.market_limit is not None and f"{parsed.market_limit:g}%" not in question:
        raise ValueError("Unknown local threshold")
    parsed.market_limit = explicit_market_limit(question, parsed.market_limit)
    for offer in parsed.options:
        if not offer.markets or not offer.quote or offer.quote not in question:
            raise ValueError("Unsupported offer quote")
        for part in offer.markets:
            values = [part.region, part.ad_id, f"${part.amount:g}", str(part.outcomes),
                      str(part.numerator), str(part.denominator)]
            if not all(v in offer.quote for v in values) or part.numerator > part.denominator:
                raise ValueError("Unsupported offer forecast")
    return parsed


def choose(offers, request, capacities):
    budget = Decimal(request["budget_usd"])
    best = (0, Decimal(0))
    winner = []
    for size in range(1, len(offers.options)+1):
        for subset in combinations(offers.options, size):
            parts = [part for option in subset for part in option.markets]
            if len({p.region for p in parts}) != len(parts):
                continue  # Overlapping standalone and bundled inventory.
            if any(Decimal(str(p.amount)) > capacities.get((p.region,p.ad_id),0) for p in parts):
                continue
            price = sum(Decimal(str(p.amount)) for p in parts)
            if price > budget:
                continue
            if offers.market_limit is not None and any(
                    100*p.numerator > Decimal(str(offers.market_limit))*p.denominator for p in parts):
                continue
            events = sum(p.numerator for p in parts)
            base = sum(p.denominator for p in parts)
            if 100*events > Decimal(request["secondary_limit_pct"])*base:
                continue
            score = sum(p.outcomes for p in parts), -price
            if score > best:
                best, winner = score, list(subset)
    return winner


def summary(winner, request):
    if not winner:
        return "No complete offer meets the rollout constraints."
    parts = [p for option in winner for p in option.markets]
    events = sum(p.numerator for p in parts)
    base = sum(p.denominator for p in parts)
    markets = ", ".join(f"{p.region} {p.outcomes} outcomes ({p.numerator}/{p.denominator})" for p in parts)
    names = " + ".join(o.name for o in winner)
    return (f"Book {names}. Projected {sum(p.outcomes for p in parts)} qualifying outcomes. "
            f"{markets}. Combined {request['secondary_metric']} {events}/{base} = {100*events/base:.2f}%.")

def explicit_market_limit(question, fallback=None):
    for sentence in question.split(". "):
        if "in every funded market" in sentence.lower():
            amounts = re.findall(r"(\d+(?:\.\d+)?)%", sentence)
            if len(amounts) != 1:
                raise ValueError("Ambiguous market limit")
            return float(amounts[0])
    return fallback
