"""Capture provider usage and persist case evidence outside the submission CSV."""

import json
from langchain_core.callbacks import BaseCallbackHandler


class Usage(BaseCallbackHandler):
    def __init__(self):
        self.calls = []

    def record_call(self, record):
        self.calls.append(dict(record))

    def on_llm_end(self, response, **kwargs):
        for group in response.generations:
            message = group[0].message
            usage = message.usage_metadata or {}
            self.calls.append({"model": message.response_metadata.get("model_name", "Gemini"),
                               "input": usage.get("input_tokens"), "output": usage.get("output_tokens")})

    def on_llm_error(self, error, **kwargs):
        self.calls.append({"model": "Gemini", "input": None, "output": None, "error": type(error).__name__})


def save_reports(directory, traces):
    directory.mkdir(parents=True, exist_ok=True)
    lines = ["# Campaign evaluation", "", "| Case | Verdict | Checks and findings |", "|---|---|---|"]
    calls = []
    with (directory / "agent_traces.jsonl").open("w", encoding="utf-8", newline="\n") as stream:
        for trace in traces:
            stream.write(json.dumps(trace, ensure_ascii=False, allow_nan=False) + "\n")
            calls.extend(trace["calls"])
            reason = " / ".join(trace["errors"]) or "Evidence, metrics, comparisons and budget checks passed."
            if trace.get("row", {}).get("creative_recommendations_json"):
                reason += " Checked citations, explicit breach claims and funding priorities."
            if trace.get("audited_need", {}).get("segment"):
                reason += " Checked timestamp against the delivery segment."
            if trace["review"]:
                reason += " CrewAI " + trace["review"]
            reason = " ".join(reason.split()).replace("|", "/")
            lines.append(f"| {trace['case_id']} | {trace['verdict']} | {reason} |")
    (directory / "evaluation.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    rates = {"openai/gpt-oss-120b": (0.33, 0.71), "openai/gpt-oss-20b": (0.17, 0.36),
             "gemini-3.1-flash-lite": (0.25, 1.50), "gemini-3.5-flash-lite": (0.30, 2.50),
             "gemini-3.5-flash": (1.50, 9.00), "gemini-3.6-flash": (0.75, 3.75),
             "gemini-3.7-flash": (0.75, 3.75), "gemini-3.8-flash": (0.75, 3.75)}
    def measured(call):
        return call["input"] is not None and call["output"] is not None

    def cost(call):
        model = call["model"].removeprefix("models/")
        if model not in rates:
            raise ValueError(f"Missing pricing for {model}")
        a, b = rates[model]
        return (a * call["input"] + b * call["output"]) / 1_000_000

    known = [c for c in calls if measured(c)]
    rejected = sum(c.get("error") == "HTTP 429" for c in calls)
    missing = len(calls) - len(known) - rejected
    recorded = sum(c["input"] + c["output"] for c in known)
    subtotal = sum(map(cost, known))
    extra_tokens = extra_cost = 0
    for t in traces:
        local = [c for c in t["calls"] if measured(c)] or known
        for call in t["calls"]:
            if measured(call) or not local or call.get("error") == "HTTP 429":
                continue
            peers = [c for c in local if c["model"] == call["model"]] or local
            extra_tokens += sum(c["input"] + c["output"] for c in peers) / len(peers)
            extra_cost += sum(map(cost, peers)) / len(peers)
    n = len(traces)
    usage = ["# Model usage", "", f"Requests {n}, calls {len(calls)}, recorded tokens {recorded:,}.",
             f"Known paid equivalent USD {subtotal:.6f}.",
             f"Rate-limited HTTP requests excluded from token estimates: {rejected}.", ""]
    for model in sorted({c["model"] for c in known}):
        group = [c for c in known if c["model"] == model]
        a, b = rates[model.removeprefix("models/")]
        usage.append(f"- {model} / {len(group)} measured calls / {sum(c['input'] for c in group):,} input "
                     f"and {sum(c['output'] for c in group):,} output tokens / USD {a} and {b} per million.")
    if missing and not known:
        usage.append("No measured calls available for estimation.")
    elif n:
        usage.extend(["", f"{missing} calls lack counts. Estimated additional {extra_tokens:,.0f} tokens "
                      f"and USD {extra_cost:.6f}.",
                      f"Estimated total {recorded + extra_tokens:,.0f} tokens and USD {subtotal + extra_cost:.6f}.",
                      f"Estimated average per request {(recorded + extra_tokens)/n:,.2f} tokens "
                      f"and USD {(subtotal + extra_cost)/n:.8f}.", "",
                      "Each missing call uses the mean tokens and paid cost of measured calls for the same request "
                      "and model where possible, then the same request, then the run. Batch calls are attributed "
                      "to the first request in a batch. Totals include retained checkpoint work and recorded retries. "
                      "Rejected calls may be free. Estimates are planning figures, not provider billing."])
    usage.append("See [Google pricing](https://aistudio.google.com/docs/pricing).")
    if any(t.get("gemini_input_cache") for t in traces):
        usage.append("Hybrid run used saved Gemini term extractions and available frame observations. "
                     "Reported calls include retained work in this run. Earlier creation of reused inputs "
                     "is excluded from incremental API costs.")
    if any(c["model"].startswith("openai/") for c in calls):
        usage.append("Groq uses standard uncached [GPT-OSS pricing](https://console.groq.com/docs/model/openai/gpt-oss-120b).")
    (directory / "usage_report.md").write_text("\n".join(usage) + "\n", encoding="utf-8")
