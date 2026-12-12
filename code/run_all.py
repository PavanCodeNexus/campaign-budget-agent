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
from pydantic import BaseModel, PrivateAttr
from evidence import retrieve
from terms import INSTRUCTIONS, RequestTerms

from evaluation.report import Usage, save_reports
from evaluation.reviewer import review
from main import ROOT, HEADER, run_case, write_rows
from model import configured_chat
from obligations import obligations
from evaluation.claims import check_claims
from evaluation.main import evaluate
from terms import resolve_terms
from recheck import read_archive, recheck


DATASET = ROOT / "dataset"
RUN = ROOT / "scored-run"


def save(path, record):
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(record, ensure_ascii=False, allow_nan=False), encoding="utf-8")
    temporary.replace(path)


class Pace(BaseCallbackHandler):
    def __init__(self, interval=4.3):
        self.lock = Lock()
        self.next_call = 0
        self.interval = interval

    def on_chat_model_start(self, *args, **kwargs):
        with self.lock:
            sleep(max(0, self.next_call - monotonic()))
            self.next_call = monotonic() + self.interval


class CaseTerms(RequestTerms):
    case_id: str
    _need: dict = PrivateAttr(default_factory=dict)

    @property
    def need(self):
        return self._need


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


def run_one(request, chat, folder, extracted, backup=None):
    path = folder / (request["case_id"] + ".json")
    previous = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    usage = Usage()
    usage.calls.extend(previous.get("calls", []))
    if previous.get("verdict") == "FAIL" and backup and backup["verdict"] == "PASS":
        previous = backup
    if previous.get("request") == request and previous.get("verdict") in {"PASS", "REVIEW"}:
        row = previous["row"]
        need = extracted.need
        missing = (need["creative"] and not row["creative_recommendations_json"]
                   or need["test"] and not any(t["status"] == "proposed" for t in row["comparisons_json"]))
        if (not missing and not check_claims(row)
                and (previous.get("audited_need") == need or not (need["approval"] or need["segment"]))
                and ("peers" in previous.get("evidence", {}) or not retrieve(DATASET, request)["peers"])):
            evidence = retrieve(DATASET, request)
            if evidence == ({"peers": []} | previous["evidence"]):
                try:
                    terms = resolve_terms(request, evidence, chat, extracted.model_copy(deep=True), replay=True)
                    terms["clearance"] = previous.get("clearance", {})
                    if not evaluate(request, evidence, terms, row):
                        return previous | {"calls": usage.calls, "audited_need": need}
                except ValueError as exc:
                    print("Checkpoint revalidation requires retry", type(exc).__name__, flush=True)
    for attempt in range(2):
        traces = []
        try:
            run_case(DATASET, request, chat, traces=traces, usage=usage, extracted=extracted)
            result = traces[0]
            result["audited_need"] = extracted.need
        except Exception as exc:
            message = str(exc).lower()
            status = "quota" if "429" in message or "quota" in message else type(exc).__name__
            if isinstance(exc, ValueError) and message.startswith(("copy the", "creative observation", "the visible limits")):
                status = message
            print(request["case_id"], status, flush=True)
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
    parser.add_argument("--recheck", type=Path, nargs="+", help="Earlier scored trace archives, newest first.")
    args = parser.parse_args()
    chat = configured_chat(ROOT)
    if chat is None:
        raise SystemExit("Configure Gemini before running scored cases.")
    interval = 13 if chat.model.endswith("-flash") else 4.3
    chat = chat.model_copy(update={"callbacks": [Pace(interval)]})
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
    archives = [read_archive(path) for path in args.recheck or []]
    backups = {}
    archive = folder / "agent_traces.jsonl"
    if archive.exists():
        with archive.open(encoding="utf8") as stream:
            backups = {t["case_id"]: t for t in map(json.loads, stream)}
    print(f"Checkpoint directory {folder}", flush=True)
    with ThreadPoolExecutor(max_workers=3) as pool:
        for offset in range(0, len(requests), 12):
            batch = requests[offset:offset + 12]
            parsed, calls = extract_batch(batch, chat, folder)
            needs, audit_calls = obligations(batch, DATASET, chat, folder, save)
            calls = calls + audit_calls
            extracted = {entry.case_id: entry for entry in parsed.results}
            for request in batch:
                entry = extracted[request["case_id"]]
                need = needs[entry.case_id].copy()
                if need["segment"] and not any(p["segments"] for p in retrieve(DATASET, request)["placements"]):
                    need["segment"] = False
                if need["segment"] and "later test" in request["question"].casefold():
                    need["test"] = True
                if not (entry.visual_review or need["segment"] or need["approval"] in request["question"]):
                    need["approval"] = ""
                entry._need = need
            def execute(request):
                key = request["case_id"]
                if archives:
                    path = folder / (key + ".json")
                    latest = json.loads(path.read_text(encoding="utf8"))
                    candidates = [latest] if not latest["errors"] else [a.get(key) for a in archives]
                    checked = recheck(DATASET, request, extracted[key], chat, candidates, latest["calls"])
                    if checked:
                        return checked
                    print("No valid replay", key, flush=True)
                    return latest | {"verdict": "FAIL", "errors": ["Checkpoint could not be validated"]}
                return run_one(request, chat, folder, extracted[key], backups.get(key))
            results = list(pool.map(execute, batch))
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
        prior = next((a.get(trace["case_id"]) for a in archives if a.get(trace["case_id"], {}).get("review")), None)
        if prior and prior["row"] == trace["row"] and prior["evidence"] == trace["evidence"]:
            trace["review"] = prior["review"]
            trace["verdict"] = prior["verdict"]
            if prior["verdict"] == "REVIEW":
                arms = sorted({(item["scope"]["scope_id"], item["ad"]["ad_id"], arm["comparison_id"])
                               for item in trace["evidence"]["placements"] for arm in item["arms"]})
                trace["review"] += f" Rechecked arm membership (scope, ad, comparison) {arms}. Only these assignments support the observed comparison. See README."
            trace["calls"].extend(prior["calls"][-1:])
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
