"""Run the first official worked sample through the campaign graph."""

import argparse
import csv
import json
from pathlib import Path
from typing import TypedDict

from langgraph.graph import END, START, StateGraph

from evidence import retrieve
from model import Observation, configured_model
from sample_plan import plan


ROOT = Path(__file__).resolve().parent.parent
HEADER = (
    "case_id", "allocations_json", "unallocated_budget_usd", "decision_metrics_json",
    "creative_recommendations_json", "comparisons_json", "evidence_refs_json", "rationale",
)


class State(TypedDict, total=False):
    request: dict
    evidence: dict
    row: dict


def run_sample(dataset, model):
    with (dataset / "sample_marketing_requests.csv").open(encoding="utf-8-sig", newline="") as source:
        request = next(csv.DictReader(source))
    graph = (
        StateGraph(State)
        .add_node("retrieve_evidence", lambda state: {"evidence": retrieve(dataset, state["request"])})
        .add_node("plan_rollout", lambda state: {"row": plan(state["request"], state["evidence"], dataset, model)})
        .add_edge(START, "retrieve_evidence")
        .add_edge("retrieve_evidence", "plan_rollout")
        .add_edge("plan_rollout", END)
        .compile()
    )
    return graph.invoke({"request": request})["row"]


def write_row(path, row):
    with path.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, HEADER, lineterminator="\n")
        writer.writeheader()
        writer.writerow({key: json.dumps(value, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
                         if key.endswith("_json") else value for key, value in row.items()})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--offline", action="store_true", help="Decode the sample frame without a Gemini call.")
    parser.add_argument("--output", type=Path, default=ROOT / "sample_output.csv")
    args = parser.parse_args()
    model = None if args.offline else configured_model(ROOT)
    if not args.offline:
        if model is None:
            parser.error("Set GOOGLE_API_KEY in .env or use --offline for local verification.")
        response = model.invoke("Return the word ready in the detail field.")
        if not isinstance(response, Observation) or response.detail.strip().lower() != "ready":
            raise SystemExit("Gemini structured text smoke check did not return the expected result.")
        print("Gemini structured text check passed.")
    row = run_sample(ROOT / "dataset", model)
    if model is not None:
        print("Gemini sample-frame inspection passed.")
    write_row(args.output, row)
    print(f"Wrote sample {row['case_id']} to {args.output}")


if __name__ == "__main__":
    main()
