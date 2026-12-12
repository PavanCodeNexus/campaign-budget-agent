# Project Structure

```
code/
├── agent/
│   ├── graph.py          # LangGraph definition (nodes and edges)
│   ├── state.py          # Shared state schema
│   ├── nodes.py          # Node functions: brief, query, inspect, plan, evaluate
│   └── prompts.py        # Prompt templates (structured prompting)
├── tools/
│   ├── brief.py          # get_campaign_brief
│   ├── performance.py    # query_performance
│   ├── creative.py       # inspect_creative (VLM / frame extraction)
│   ├── compare.py        # compare_ads
│   └── test_proposal.py  # propose_test
├── evaluator/
│   ├── evidence.py       # checks tool calls vs. decisions
│   ├── math_checks.py    # recompute ratios, budget totals
│   └── reviewer.py       # bounded CrewAI evidence review
├── tests/
│   └── test_evaluator.py # pytest suite
├── output/
│   └── writer.py         # writes output.csv
├── logging_utils.py      # scored runtime trace and usage recorder
├── main.py               # entry point: run all requests
├── requirements.txt
└── README.md
dataset/                  # provided, excluded from submission zip
docs/                     # PRD, TECH_STACK, FEATURES, STRUCTURE, API, TRD, PROJECT_OUTCOMES
.env.example              # key names only, no real keys
```

Write generated output.csv at the repository root. Include scored traces, evaluation/evaluation.md, and evaluation/usage_report.md inside code.zip. Put the development log.txt and agent-trace.zip at the root of chat_transcript.zip. Preserve runnable paths.
