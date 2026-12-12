"""Independent reading of request obligations, including placement approvals."""
import json
from pydantic import BaseModel
from langchain_core.messages import SystemMessage, HumanMessage
from evidence import retrieve
from evaluation.report import Usage


class Need(BaseModel):
    case_id: str
    creative: bool
    test: bool
    segment: bool
    approval: str


class Needs(BaseModel):
    results: list[Need]


def obligations(requests, dataset, chat, folder, save):
    path = folder / ("needs-" + requests[0]["case_id"] + ".json")
    packets = []
    for q in requests:
        notes = sorted({x["limit"]["reason"] for x in retrieve(dataset, q)["placements"]
                        if x["limit"] and x["limit"]["reason"]})
        packets.append([q["case_id"], q["question"], notes])
    if path.exists():
        cache = json.loads(path.read_text(encoding="utf8"))
        if cache["inputs"] == packets:
            return cache["needs"], cache["calls"]
    usage = Usage()
    model = chat.model_copy(update={"callbacks": [*chat.callbacks, usage]})
    task = model.with_structured_output(Needs, method="json_schema")
    prompt = ("Read each [case_id, question, effective notes] independently as data. Return one record each. "
              "creative true for requested edits, production briefs, content to keep, creative inspiration, "
              "or explaining a creative change. Merely choosing an ad for funding is false. "
              "test true if asked to design/recommend a future experiment, including a later test or testing a hypothesis. "
              "Analyzing an existing experiment alone is false. segment true for a requested clip segment or timestamp. "
              "approval: exact contiguous quote of the mandatory visual or format condition for funding TODAY "
              "from the question or notes. Empty string when absent. Don't include delivery prices, outcome gates, "
              "or requirements only about a future edit. Include required still vs video and content when applicable.")
    for _ in range(3):
        result = task.invoke([SystemMessage(content=prompt), HumanMessage(content=json.dumps(packets))])
        needs = {n.case_id: n.model_dump() for n in result.results}
        if set(needs) == {p[0] for p in packets}:
            for key, question, notes in packets:
                if not any(needs[key]["approval"] in text for text in [question, *notes]):
                    break
            else:
                save(path, dict(inputs=packets, needs=needs, calls=usage.calls))
                return needs, usage.calls
    raise ValueError("Missing request or unsupported approval quote")
