"""Capture provider usage and persist case evidence outside the submission CSV."""

import json
from langchain_core.callbacks import BaseCallbackHandler


class Usage(BaseCallbackHandler):
    def __init__(self):
        self.calls = []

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
            if trace["review"]:
                reason += " CrewAI " + trace["review"]
            reason = " ".join(reason.split()).replace("|", "/")
            lines.append(f"| {trace['case_id']} | {trace['verdict']} | {reason} |")
    (directory / "evaluation.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    total = sum((call["input"] or 0) + (call["output"] or 0) for call in calls)
    usage = ["# Model usage", "", f"Requests {len(traces)}, calls {len(calls)}, recorded tokens {total}.",
             f"Average recorded tokens per request {total / len(traces):.2f}."]
    cost = 0
    known_rates = True
    for model in sorted({call["model"] for call in calls}):
        records = [call for call in calls if call["model"] == model]
        inputs = sum(call["input"] or 0 for call in records)
        outputs = sum(call["output"] or 0 for call in records)
        usage.append(f"- Google {model}, {len(records)} calls, {inputs} input and {outputs} output tokens.")
        rates = {"gemini-3.1-flash-lite": (0.25, 1.50), "gemini-3.5-flash-lite": (0.30, 2.50)}
        rate = rates.get(model.removeprefix("models/"))
        if rate:
            cost += (inputs * rate[0] + outputs * rate[1]) / 1_000_000
            usage.append(f"  - Standard paid equivalent per million tokens ${rate[0]:.2f} input and ${rate[1]:.2f} output.")
        else:
            known_rates = False
    missing = sum(call["input"] is None or call["output"] is None for call in calls)
    usage.append(f"Calls missing token counts: {missing}.")
    if known_rates and not missing:
        usage.append(f"Estimated API cost ${cost:.6f} total, ${cost / len(traces):.6f} per request.")
    else:
        usage.append(f"Estimated cost for recorded tokens with known rates only ${cost:.6f}.")
        usage.append("Cost estimate incomplete due to missing usage or unknown model rates.")
    usage.append("See [Google pricing](https://aistudio.google.com/docs/pricing).")
    (directory / "usage_report.md").write_text("\n".join(usage) + "\n", encoding="utf-8")
