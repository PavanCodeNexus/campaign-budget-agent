# Campaign request planner

Extract the contents of code.zip into a directory named `code` beside the supplied `dataset` directory. Run from their common parent with Python (tested with 3.10.4) and FFmpeg on the executable path. The archive includes a blank key template in `code/.env.example`. Copy it to the parent directory as `.env`.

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

To reproduce the full run after setup, use `python code/run_all.py`. The recorded run started with gemini-3.1-flash-lite and resumed on gemini-3.5-flash-lite when the daily quota was exhausted. Later retries also used Gemini Flash. The usage report lists the model identifiers returned by the provider. Select an available model in the parent .env before starting. Responses, visual descriptions and advisory verdicts can vary across runs. See evaluation/usage_report.md for measured totals, missing-call estimates and per-request averages. Free tier limits can interrupt the run.

The planner checks completed arms by publication date and compares observed results against the requested event. Interpret a change as isolated only when the other features were held fixed. The initial reviewer of case_47 included an outside ad. In ab-test_47, ad_58 and ad_162 shared scope_177, audience, placement, dates, media, offer, body copy, CTA and spend. The treatment added an opening line. The observed difference applies to this comparison. Replication is needed before generalizing it. The reviewer now receives experimental records separately from the broader allocation summary.

Run `python code/run_all.py` from the repository root with Gemini configured. The runner processes marketing requests in batches of 12, saves checkpoints under `scored-run/`, and retries failed cases. Repeating the command reuses checkpoints for unchanged code and data. Use `--resume DIRECTORY_NAME` only after checking that the saved decisions remain compatible with the inputs, model and planning logic.

After all cases pass automated checks, the runner samples up to three analyzed comparisons for advisory review and publishes `output.csv` and the reports in `code/evaluation/`. Inspect REVIEW verdicts before submission. Usage totals cover recorded calls in the selected run. Interrupted calls may have no usage metadata.


## Creative audit

A second structured reading of each batch checks for required creative work, test design and visual approvals. When an explicit visual condition applies, eligible candidates are compared before allocation. The trace cites the supporting frame or inspected asset. The checks use sampled evidence, so an absent frame may lead to a conservative hold. Any later test is separate from the rollout.

The evaluator checks explicit breach language against the named ad's secondary verdict, rejects funding priority that contradicts positive allocations, and checks cited video intervals against the segment records. These lexical checks detect common contradictions but cannot prove arbitrary free-form statements. They are validation checks only. All spending decisions use the objective, evidence, placement restrictions and caps.


## Revalidation and review notes

The submitted run reused prior Gemini observations and terms when API limits interrupted live generation. The local --recheck option uses previous trace archives and matching checkpoints. It compares the request and retrieved evidence, reruns the evaluator, and rejects unresolved cases before publication. Retried cases can reuse inspected assets and completed comparisons. The live command above starts from the supplied dataset without needing development checkpoints. Individual outputs can differ. The three original advisory reviews were retained for unchanged plans. Usage includes recorded checkpoint calls, with missing tokens estimated separately. Development probes and interrupted attempts without saved usage are outside that report.

A manual spot check of the original rows with both arrays empty covered 43 and 118 (minimum outcomes), 199 and 329 (funnel discrepancies), 256, 546 and 585 (market and ad funding), 389 (audited booking quality), 450 (qualified delivery breakdown) and 492 (capacity before cutoff). None explicitly required a creative edit, new brief or proposed experiment. The independent request scan found additional cases outside this sample, including 581 and 610, that asked which visual details to keep.
