# Project Outcomes

## Deliverables
1. `code.zip` contains the runnable agent, evaluator, prompts, dependencies, reproduction README, scored traces, and both required reports under `evaluation/`. Exclude the dataset, credentials, caches, and installed dependencies.
2. `output.csv` contains the exact eight official columns and all 500 scored case IDs.
3. `chat_transcript.zip` has `log.txt` and `agent-trace.zip` at its root.

## Success criteria
- The generated CSV matches the schema and covers every scored case exactly once.
- Funding conforms to eligibility, the secondary guardrail, and the request, scope, and ad limits.
- Evaluator runs end to end and reports pass/fail per request.
- Agent cites retrieved evidence for every recommendation.

## Interview readiness
Be ready to explain:
- How LangGraph, LangChain, and CrewAI divide responsibility and how the evaluator verifies decisions.
- Which decisions the LLM makes versus which code enforces.
- One example where the agent rejected the highest-click ad because of its guardrail.
- What you would test next with more time.

## Timeline (20 hours remaining)

| Hours | Milestone |
| --- | --- |
| 0-2 | Configure Gemini in .env. Verify structured text, one media input, usable quota, and one worked case. |
| 2-8 | Build cutoff-aware SQLite retrieval, placement metrics, budget checks, and planning. |
| 8-12 | Finish the CSV writer and evaluator. Verify sample cases and exercise bounded CrewAI review. |
| 12-16 | Start the 500-case run, measure throughput, resume incomplete cases, and fix failures. |
| 16-20 | Verify output coverage, checks, archives, and reproducibility. Submit and prepare for the interview. |
