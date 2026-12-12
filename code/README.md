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
