# Phase 1 worked sample

Run from the repository root with Python and FFmpeg on the executable path.

```text
python -m pip install -r code/requirements.txt
python code/main.py --offline
```

For the Gemini checks, copy `.env.example` to `.env` locally and set `GOOGLE_API_KEY`. Run `python code/main.py` to verify structured text and inspect one extracted frame. Set `GEMINI_MODEL` if your account uses a different model.

The workflow reads the first official worked request and writes one row to the root-level `sample_output.csv`. The offline run uses reported segment engagement and verifies frame extraction. The Gemini run adds a visible frame observation to the cited evidence. The scored output and full evaluator are scheduled for later phases.
