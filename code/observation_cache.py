"""Project previous model observations into the input of a new hybrid run."""
import json
import re

from evidence import retrieve


def load_observations(path, dataset):
    observations = {}
    with path.open(encoding="utf8") as stream:
        for trace in map(json.loads, stream):
            request = trace["request"]
            current = retrieve(dataset, request)
            if current != ({"peers": []} | trace["evidence"]):
                raise ValueError("Source data changed since observation")
            notes = {r["source_id"]:r["detail"] for r in trace["row"]["evidence_refs_json"]}
            assets = {}
            for x in current["placements"] + current["peers"]:
                aid = x["ad"]["ad_id"]
                detail = notes.get(aid, "")
                if " Approval check for " in detail:
                    proof = detail.split(" Approval check for ",1)[1].partition(" / ")[2]
                    if proof:
                        match = re.match(r"At ([\d.]+)s (.*)", proof, re.S)
                        assets[aid] = [round(1000*float(match[1])),match[2]] if match else [None,proof]
                elif aid + ": " in detail:
                    assets[aid] = [0,detail.rsplit(aid + ": ",1)[1]]
                for s in x["segments"]:
                    segment = notes.get(s["segment_report_id"], "")
                    match = re.search(r"frame at ([\d.]+)s: (.*)", segment, re.S)
                    if match:
                        ms = round(1000*float(match[1]))
                        if s["segment_start_ms"] <= ms < s["segment_end_ms"]:
                            assets[s["segment_report_id"]] = [ms,match[2]]
            observations[trace["case_id"]] = request, assets
    return observations
