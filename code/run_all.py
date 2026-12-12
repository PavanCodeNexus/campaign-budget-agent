"""Checkpoint scored requests and publish only a complete validated run."""

import csv
import argparse
import hashlib
import json
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from time import monotonic, sleep
from threading import Lock
from langchain_core.callbacks import BaseCallbackHandler
from langchain_core.messages import SystemMessage, HumanMessage
from pydantic import BaseModel
from evidence import retrieve
from terms import INSTRUCTIONS, RequestTerms

from evaluation.report import Usage, save_reports
from evaluation.reviewer import review
from main import ROOT, HEADER, run_case, write_rows
from model import configured_chat


DATASET = ROOT / "dataset"
RUN = ROOT / "scored-run"


def save(path, record):
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(record, ensure_ascii=False, allow_nan=False), encoding="utf-8")
    temporary.replace(path)


class Pace(BaseCallbackHandler):
    def __init__(self):
        self.lock = Lock()
        self.next_call = 0

    def on_chat_model_start(self, *args, **kwargs):
        with self.lock:
            sleep(max(0, self.next_call - monotonic()))
            self.next_call = monotonic() + 4.3


class CaseTerms(RequestTerms):
    case_id: str


class Batch(BaseModel):
    results: list[CaseTerms]


def extract_batch(requests, chat, folder):
    batch_path = folder / ("terms-" + requests[0]["case_id"] + ".json")
    if batch_path.exists():
        stored = json.loads(batch_path.read_text(encoding="utf-8"))
        return Batch.model_validate(stored["data"]), stored["calls"]
    usage = Usage()
    payload = []
    for request in requests:
        items = retrieve(DATASET, request)["placements"]
        limits = {x["limit"]["limit_id"]: x["limit"] for x in items if x["limit"]}
        payload.append(request | {"visible_ad_limits": list(limits.values())})
    client = chat.model_copy(update={"callbacks": [*chat.callbacks, usage]})
    for attempt in range(3):
        try:
            result = client.with_structured_output(Batch, method="json_schema").invoke([
                SystemMessage(content=INSTRUCTIONS + " Process each request independently. Return exactly one "
                              "result per supplied case_id. Keep default quotes empty. For simple funding "
                              "questions without a creative question set all review flags false."),
                HumanMessage(content=json.dumps(payload, ensure_ascii=False)),
            ])
            if result and {r.case_id for r in result.results} == {r["case_id"] for r in requests}:
                save(batch_path, {"data": result.model_dump(mode="json"), "calls": usage.calls})
                return result, usage.calls
        except Exception as exc:
            if "PerDay" in str(exc):
                raise SystemExit("Gemini daily quota reached. Resume with the same command.")
            print("Batch retry", type(exc).__name__, flush=True)
            sleep(20)
    raise SystemExit("Term extraction failed. Checkpoint saved.")


def run_one(request, chat, folder, extracted):
    path = folder / (request["case_id"] + ".json")
    previous = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    if previous.get("request") == request and previous.get("verdict") in {"PASS", "REVIEW"}:
        if "peers" in previous.get("evidence", {}) or not retrieve(DATASET, request)["peers"]:
            return previous
    usage = Usage()
    usage.calls.extend(previous.get("calls", []))
    for attempt in range(2):
        traces = []
        try:
            run_case(DATASET, request, chat, traces=traces, usage=usage, extracted=extracted)
            result = traces[0]
        except Exception as exc:
            message = str(exc).lower()
            status = "quota" if "429" in message or "quota" in message else type(exc).__name__
            if isinstance(exc, ValueError) and message.startswith(("copy the", "creative observation", "the visible limits")):
                status = message
            extracted = None
            result = {"request": request, "case_id": request["case_id"], "errors": [status],
                      "calls": usage.calls, "verdict": "FAIL", "review": ""}
        save(path, result)
        if result["verdict"] != "FAIL" or attempt:
            break
        sleep(15 if "quota" in result["errors"] else 1)
    return result


def publish(traces):
    destination = RUN / "output.csv"
    write_rows(destination, [trace["row"] for trace in traces])
    with destination.open(encoding="utf-8", newline="") as stream:
        reader = csv.DictReader(stream)
        if tuple(reader.fieldnames) != HEADER:
            raise ValueError("Output header mismatch")
        for row, trace in zip(reader, traces, strict=True):
            if row["case_id"] != trace["case_id"]:
                raise ValueError("Output case mismatch")
            for key in HEADER:
                if key.endswith("_json"):
                    entries = json.loads(row[key])
                    if not isinstance(entries, list) or any(not isinstance(x, dict) for x in entries):
                        raise ValueError(f"Invalid {key} for {row['case_id']}")
    save_reports(ROOT / "code/evaluation", traces)
    destination.replace(ROOT / "output.csv")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--resume", help="Reuse a compatible run after a retrieval or retry fix.")
    args = parser.parse_args()
    chat = configured_chat(ROOT)
    if chat is None:
        raise SystemExit("Configure Gemini before running scored cases.")
    chat = chat.model_copy(update={"callbacks": [Pace()]})
    with (DATASET / "marketing_requests.csv").open(encoding="utf-8-sig", newline="") as stream:
        requests = list(csv.DictReader(stream))
    if not requests or len({r["case_id"] for r in requests}) != len(requests):
        raise ValueError("Invalid request coverage")
    signature = hashlib.sha256(chat.model.encode())
    for path in sorted(Path(__file__).parent.rglob("*.py")):
        signature.update(path.read_bytes())
    for path in sorted(DATASET.rglob("*")):
        if path.is_file():
            signature.update(path.read_bytes())
    folder = RUN / signature.hexdigest()[:16]
    if args.resume:
        if len(args.resume) != 16 or any(c not in "0123456789abcdef" for c in args.resume):
            parser.error("Invalid checkpoint directory")
        folder = RUN / args.resume
        if not folder.is_dir():
            parser.error("Missing checkpoint directory")
    folder.mkdir(exist_ok=True, parents=True)
    traces = []
    print(f"Checkpoint directory {folder}", flush=True)
    with ThreadPoolExecutor(max_workers=3) as pool:
        for offset in range(0, len(requests), 12):
            batch = requests[offset:offset + 12]
            parsed, calls = extract_batch(batch, chat, folder)
            extracted = {entry.case_id: entry for entry in parsed.results}
            results = list(pool.map(lambda request: run_one(request, chat, folder, extracted[request["case_id"]]), batch))
            results[0] = results[0] | {"calls": calls + results[0]["calls"]}
            traces.extend(results)
            print(len(traces), Counter(t["verdict"] for t in traces),
                  Counter(e for t in results for e in t["errors"]), flush=True)
            if sum("quota" in t["errors"] for t in results) >= 3:
                break
    if len(traces) != len(requests) or any(t["errors"] for t in traces):
        save_reports(folder, traces)
        raise SystemExit("Incomplete run. Check the evaluation report before resuming.")
    selected = [t for t in traces if any(test["status"] == "analyzed" for test in t["row"]["comparisons_json"])]
    for trace in selected[:3]:
        if trace["review"]:
            continue
        usage = Usage()
        reviewer = chat.model_copy(update={"callbacks": [*chat.callbacks, usage]})
        try:
            note = review(reviewer, trace["request"], trace["evidence"], trace["row"], trace["errors"])
        except Exception as exc:
            note = f"REVIEW unavailable ({type(exc).__name__})"
        trace["review"] = note
        trace["calls"].extend(usage.calls)
        if not note.startswith("PASS"):
            trace["verdict"] = "REVIEW"
        save(folder / ("review-" + trace["case_id"] + ".json"), trace)
    publish(traces)


if __name__ == "__main__":
    main()
