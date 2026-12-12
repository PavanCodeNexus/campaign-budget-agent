"""Evaluate the worked suite offline, with labels read only after planning."""

import csv
import json

from main import ROOT, run_case
from evaluation.report import save_reports


def allocations(entries):
    return sorted((item["ad_variant_id"], item["scope"]["scope_id"], item["allocation_usd"])
                  for item in entries)


def main():
    dataset = ROOT / "dataset"
    traces = []
    with (dataset / "sample_marketing_requests.csv").open(encoding="utf-8", newline="") as stream:
        for request in csv.DictReader(stream):
            run_case(dataset, request, traces=traces)
    with (dataset / "sample_output.csv").open(encoding="utf-8", newline="") as stream:
        worked = {r["case_id"]: r for r in csv.DictReader(stream)}
    for trace in traces:
        expected = worked[trace["case_id"]]
        actual = trace["row"]
        if (allocations(actual["allocations_json"]) != allocations(json.loads(expected["allocations_json"]))
                or actual["unallocated_budget_usd"] != float(expected["unallocated_budget_usd"])):
            trace["errors"].append("Worked allocation differs")
            trace["verdict"] = "FAIL"
    save_reports(ROOT / "sample-run" / "offline", traces)
    failed = [t["case_id"] for t in traces if t["errors"]]
    print(f"{len(traces) - len(failed)}/{len(traces)} offline sample checks passed. Failures: {failed}")
    if failed:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
