# TRD: Technical Design

## 1. Architecture
LangGraph owns the workflow. LangChain connects Gemini and its tools. CrewAI reviews a bounded set of ambiguous or disputed cases.

`load_brief → query_performance → inspect_creatives → compare → plan_budget → evaluate → (revise or write_output)`

Evaluate every request. Route actionable failures through one bounded revision and preserve individual evaluation verdicts.

## 2. State
```python
class AgentState(TypedDict):
    case_id: str
    campaign_id: str
    as_of: str
    request: dict
    brief: dict
    performance: list[dict]
    creatives: list[dict]
    comparison: list[dict]
    plan: dict
    eval_passed: bool
    revisions: int
    trace: list[dict]
```

## 3. Decision rules (code-enforced)
- Resolve campaign and case identifiers from the request. Join case_id to scope_id and delivery_id, then join report and creative evidence using delivery_id and ad_id. Select snapshots reported by as_of and track settlement.
- Calculate the request objective using the success event and applicable value terms. Support cost_per_outcome, net_value, and max_confirmed_outcomes.
- Validate scope eligibility, request budget_usd, and effective scope and ad spend or capacity limits. Fund only supported placements. Reconcile rollout and balance exactly in USD.
- Check secondary status, operator, and threshold. Cite evidence for placements and compare both metrics for recorded test arms. Keep proposed test costs separate from rollout.

## 4. LLM usage
- Use Gemini for planning, media inspection, and bounded CrewAI review. Check credentials and quota early.
- Temperature 0 for planning, to reduce variance.
- Structured JSON output validated with Pydantic before use.

## 5. Error handling
- Tool failure: retry 2 times, then record unavailable evidence and explain withheld spend.
- Rate limit: exponential backoff, then resume from the last completed request.
- Invalid LLM JSON: one repair attempt, then produce a schema-valid conservative plan and record the failure in the verdict.

## 6. Evaluation
- **Deterministic:** pytest checks for budget totals, guardrail violations, ratio correctness, and evidence coverage.
- **CrewAI review** of ambiguous or disputed cases under a bounded call budget.
- Write one verdict per scored case to evaluation/evaluation.md. Include scored traces and evaluation/usage_report.md for final-run model calls, tokens, and costs.

## 7. Security and config
- API keys in `.env`, never committed. `.env.example` lists key names only.
- No external network calls beyond the chosen LLM provider.

## 8. Testing plan
- Test cutoff, scope joins, status, both threshold directions, USD caps, and CSV coverage using starter samples and targeted fixtures.
- End-to-end run on `marketing_requests.csv`.
- Manual check of 5 random rows against raw data before submission.
