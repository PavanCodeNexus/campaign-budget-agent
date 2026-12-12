"""Run one campaign request through the evidence and planning graph."""

import argparse
import csv
import json
from pathlib import Path
from typing import TypedDict

from langgraph.graph import END, START, StateGraph

from evidence import retrieve
from model import configured_chat
from sample_plan import plan
from terms import resolve_terms


ROOT = Path(__file__).resolve().parent.parent
HEADER = (
    "case_id", "allocations_json", "unallocated_budget_usd", "decision_metrics_json",
    "creative_recommendations_json", "comparisons_json", "evidence_refs_json", "rationale",
)


class State(TypedDict, total=False):
    request: dict
    evidence: dict
    terms: dict
    row: dict


def run_case(dataset, request, chat=None, *, inspect_opening=False):
    graph = (
        StateGraph(State)
        .add_node("retrieve_evidence", lambda state: {"evidence": retrieve(dataset, state["request"])})
        .add_node("resolve_terms", lambda state: {"terms": resolve_terms(state["request"], state["evidence"], chat)})
        .add_node("plan_rollout", lambda state: {"row": plan(state["request"], state["evidence"], dataset,
                                                            state["terms"], chat, inspect_opening)})
        .add_edge(START, "retrieve_evidence")
        .add_edge("retrieve_evidence", "resolve_terms")
        .add_edge("resolve_terms", "plan_rollout")
        .add_edge("plan_rollout", END)
        .compile()
    )
    return graph.invoke({"request": request})["row"]


def load_request(dataset, case_id=None):
    paths = ["sample_marketing_requests.csv", "marketing_requests.csv"] if case_id else ["sample_marketing_requests.csv"]
    for name in paths:
        with (dataset / name).open(encoding="utf-8-sig", newline="") as source:
            for request in csv.DictReader(source):
                if case_id is None or request["case_id"] == case_id:
                    return request
    raise ValueError(f"No marketing request found for {case_id!r}.")


def write_row(path, row):
    with path.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, HEADER, lineterminator="\n")
        writer.writeheader()
        writer.writerow({key: json.dumps(value, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
                         if key.endswith("_json") else value for key, value in row.items()})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--offline", action="store_true", help="Use only structured inputs, with no Gemini call.")
    parser.add_argument("--case-id", help="Run a specific sample or scored case. Defaults to the first worked sample.")
    parser.add_argument("--output", type=Path, default=ROOT / "sample_output.csv")
    args = parser.parse_args()
    chat = None if args.offline else configured_chat(ROOT)
    if not args.offline and chat is None:
        parser.error("Set GOOGLE_API_KEY in .env or use --offline for structured-input verification.")
    dataset = ROOT / "dataset"
    request = load_request(dataset, args.case_id)
    row = run_case(dataset, request, chat, inspect_opening=args.case_id is None)
    write_row(args.output, row)
    print(f"Wrote {row['case_id']} to {args.output}")


if __name__ == "__main__":
    main()
