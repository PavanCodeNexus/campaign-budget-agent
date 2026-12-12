# Tech Stack

| Layer | Choice | Reason |
|-------|--------|--------|
| Language | Python 3.11+ | CSV, data, and LLM library support |
| Orchestration | LangGraph | Explicit steps, loops for evaluator-driven revision, easy logging |
| LLM framework | LangChain | Chat model wrappers, tool definitions, image messages |
| LLM | Gemini via langchain-google-genai | Verify structured text, media input, and usable quota early |
| Review | CrewAI | One bounded Gemini reviewer for ambiguous or disputed cases |
| Data | Python CSV and read-only SQLite | Load requests and select scoped evidence by cutoff |
| Video frames | OpenCV | Extract frames from video creatives |
| Evaluation | Deterministic checks, pytest, bounded CrewAI review | Check every case and review selected reasoning failures |
| Config | `.env` + python-dotenv | API keys stay out of code |
| Version control | Git + GitHub | Stage the runnable solution and required evaluation artifacts in code.zip |

## requirements.txt
```text
langgraph
langchain
langchain-google-genai
crewai
opencv-python
python-dotenv
pytest
```
