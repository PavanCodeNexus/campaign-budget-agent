# PRD: Are the Campaigns Working? (Marketing Campaign Agent)

## 1. Problem
A marketing agency manages 30 client campaigns. Each client has a fixed budget, a target result to improve, and a guardrail metric that must stay within a limit. Decisions about which ads to fund, where to run them, and how to split the budget are currently made manually.

## 2. Goal
Build an AI agent that reads each client's brief and campaign data, recommends a budget plan that respects every guardrail, and an evaluator that verifies the agent's evidence, comparisons, and final limits.

## 3. Users
- Agency account managers who need a clear, auditable recommendation per request.
- Hackathon judges who check output correctness, evaluation quality, and the AI interview.

## 4. Scope
**In scope**
- Load `marketing_requests.csv`, campaign briefs, scoped SQLite records, and local creative media.
- Recommend eligible ad placements with USD allocations and explain withheld spend.
- Suggest creative edits or new tests.
- Produce `output.csv` in the schema from `problem_statement.md`.
- Evaluation workflow that checks evidence, comparisons, and limits.

**Out of scope**
- Live ad platform integration or spending real money.
- A UI or dashboard.

## 5. Functional requirements
| ID | Requirement |
|----|-------------|
| FR1 | Load the campaign brief and take remaining budget, objective, and guardrail from each request. |
| FR2 | Query scoped delivery and qualifying outcomes visible at the cutoff. |
| FR3 | Inspect creative details (copy, image, video frames). |
| FR4 | Compare ads on the target metric and check the guardrail. |
| FR5 | Allocate within the request, scope, and applicable ad limits. |
| FR6 | Leave unsupported spend unallocated and state what would change the plan. |
| FR7 | Write `output.csv` in the required schema. |
| FR8 | Run an evaluator on every decision. |

## 6. Non-functional requirements
- **Reproducibility:** the same input produces the same output structure.
- **No hardcoding:** no client IDs, ad IDs, or expected answers in code.
- **Traceability:** record scored runtime traces. Keep the development log and coding session traces separately.
- **Time:** a full run on the 30-campaign dataset finishes within the submission window.

## 7. Success metrics
- Every decision cites evidence the evaluator can verify.
- Zero decisions fund an ad that breaks its guardrail.
- Rollout spend plus unallocated spend reconciles to the remaining USD budget for each request.
- Evaluator passes on all rows; failures are reported, not hidden.

## 8. Risks
| Risk | Mitigation |
|------|------------|
| LLM free-tier rate limits | Cache tool results; process clients in batches; retry with backoff |
| Video too large to send | Inspect frames at relevant timestamps |
| LLM invents numbers | Recompute every ratio from selected SQLite records in code |
