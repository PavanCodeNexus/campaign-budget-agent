# Features

## F1: Client brief retrieval
Load the campaign brief by campaign_id and use the request budget, objective, and secondary limit.

## F2: Performance query
Retrieve scoped deliveries and matching outcome and secondary reports by case_id and as_of. Compute the requested metrics.

## F3: Creative inspection
Retrieve copy and CTA and inspect relevant media. Cite the exact line, image detail, or video timestamp and source ID.

## F4: Ad comparison with guardrail check
Compare scoped placements on the request objective. Report both arms of relevant completed tests using their recorded IDs and controls. Preserve unknown guardrail checks.

## F5: Budget planning
Recommend eligible rollout placements in USD within request, scope, and ad limits. Explain the rollout balance.

## F6: Test proposal
Specify arms, variation, controls, and a decision rule covering both metrics. Where terms are supplied, check both arm prices plus fees against the rollout balance and account for delivery and reporting time.

## F7: Output writer
Writes `output.csv` in the exact schema from `problem_statement.md`.

## F8: Evaluator
Checks evidence retrieved, recomputes ratios from raw data, verifies comparisons, and confirms budget limits. Evaluate all 500 cases and record a verdict for each. Use pytest for edge cases and bounded CrewAI review for ambiguous cases.

## F9: Traceability
Capture scored runtime evidence and model usage in run traces. Save the development log and coding session traces separately.

## F10: Counterfactual Guardrail Explainer
Use the matching secondary report visible and settled by as_of. Compute current_pct = 100 * numerator / denominator for a positive denominator. Compare before rounding.

- For <=, gap_pp = max(0, current_pct - limit_pct). Explain the decrease needed.
- For >=, gap_pp = max(0, limit_pct - current_pct). Explain the increase needed.
- If current_pct is positive, relative_change_pct = 100 * gap_pp / current_pct. At a measured zero, the percentage-point gap is valid and relative change is undefined.
- Leave the gap unknown for pending or unusable evidence. Explain eligibility, capacity, and other holds separately. Propose a test only when its result could change the decision.
- The evaluator recomputes the threshold from the selected SQLite records.
