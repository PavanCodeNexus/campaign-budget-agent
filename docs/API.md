# Internal API

Tools return JSON-serializable evidence with source IDs. LangChain exposes the tools to Gemini inside the LangGraph workflow.

| Tool | Inputs | Result |
| --- | --- | --- |
| `get_campaign_brief` | `campaign_id` | Campaign goal, audience, qualifying outcome, and brief reference. The request supplies the remaining budget and decision limits. |
| `query_performance` | `case_id`, `as_of` | Eligible and excluded scopes, deliveries, visible outcome and secondary reports, and applicable scope and ad limits. |
| `inspect_creative` | `ad_id`, relevant delivery or segment references | Copy, CTA, and observed image details or video timestamps. Mark missing media or unsupported observations explicitly. |
| `compare_ads` | Request context, scoped candidates | Primary and secondary values, status, underlying counts and evidence IDs, plus confirmed guardrail breach gap when applicable. |
| `get_completed_comparisons` | `case_id`, `as_of` | Published comparison and arm IDs, delivery IDs, metrics per arm, and recorded variations and controls. |
| `propose_test` | Request, cited evidence, rollout balance | Proposed arms, variations, controls, decision rule, and cost or deadline feasibility when the request supplies the terms. |

## Official output

Write one record per scored `case_id` to root-level `output.csv` using this exact header.

```csv
case_id,allocations_json,unallocated_budget_usd,decision_metrics_json,creative_recommendations_json,comparisons_json,evidence_refs_json,rationale
```

- Each `_json` field is an array of objects. Use `[]` for an empty array.
- Each funded allocation contains `ad_variant_id`, `scope.scope_id`, and `allocation_usd`. The schema has no `action` field or action enum.
- Metric statuses are `confirmed`, `pending`, `unavailable`, `partial_window`, and `projected`. A secondary check uses `true`, `false`, or `null` for `meets_limit`.
- Comparison statuses are `analyzed` and `proposed`. A proposed comparison uses a null comparison ID.
- Unallocated budget equals the request budget minus rollout spend. Proposed tests remain in `comparisons_json`.
- An unusable metric carries a null value. Numeric zero represents a measured zero.

See the [problem statement](../problem_statement.md) and [JSON field guide](../dataset/output_json.md).
