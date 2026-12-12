# Campaign request planner

Run from the repository root with Python and FFmpeg on the executable path.

```text
python -m pip install -r code/requirements.txt
python code/main.py --offline
```

Copy `.env.example` to `.env` locally and set `GOOGLE_API_KEY`. Run `python code/main.py` to interpret request terms with Gemini and inspect one extracted frame. Set `GEMINI_MODEL` if your account uses a different model.

The workflow defaults to the first official worked request and writes one row to the root-level `sample_output.csv`. Use `--case-id` to select another sample or scored request and `--output` to choose its destination. For creative questions Gemini reviews supplied copy and, when relevant, images and sampled video frames. The planner groups completed tests by recorded arm and computes feasibility from quoted test costs and available scheduling terms.

The planner applies the request's objective and secondary threshold to placement-level reports available at `as_of`. It uses Gemini to extract explicit request terms such as whole-booking requirements and quoted unit contributions. Code checks cited terms, computes projections and ranks placements, and enforces USD and capacity limits. The offline run uses structured inputs only and is intended for local checks where additional terms are unnecessary.

Run the planner and comparison checks from `code/` with `python -m unittest discover -s tests`.

## Evaluation

Run `python code/check_samples.py` from the repository root to evaluate the 37 worked requests offline. The runner checks allocations against the worked answers after producing the plans. This run covers structured data, with live interpretation and creative review disabled.

Run `python code/main.py --review` for one live worked example. A published comparison or a failed check can trigger a single advisory CrewAI review. The reviewer uses the configured Gemini client. It cannot change allocations. A failed automated check blocks CSV writing. Review findings and reviewer failures remain visible for inspection.

The local `sample-run/` directory holds case traces, verdicts, and usage reports. Each trace contains the selected source records, generated plan, evaluation findings, reviewer response and recorded model usage. The official scored run uses its own reports.

## Scored requests

Run `python code/run_all.py` from the repository root with Gemini configured. The runner processes marketing requests in batches of 12, saves checkpoints under `scored-run/`, and retries failed cases. Repeating the command reuses checkpoints for unchanged code and data. Use `--resume DIRECTORY_NAME` only after checking that the saved decisions remain compatible with the inputs, model and planning logic.

After all cases pass automated checks, the runner samples up to three analyzed comparisons for advisory review and publishes `output.csv` and the reports in `code/evaluation/`. Inspect REVIEW verdicts before submission. Usage totals cover recorded calls in the selected run. Interrupted calls may have no usage metadata.
