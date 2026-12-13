"""Groq text completions paired with the existing Gemini media client."""
from dataclasses import dataclass, field, replace
import json
import re
from threading import Lock
from time import sleep, monotonic
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from langchain_core.messages import AIMessage
from pydantic import SecretStr


class GroqError(RuntimeError):
    pass


class GroqLimit(GroqError):
    pass


class SchemaError(GroqError):
    pass


class TokenPacer:
    def __init__(self):
        self.lock = Lock()
        self.ready = 0

    def reserve(self):
        with self.lock:
            sleep(max(0, self.ready - monotonic()))
            self.ready = monotonic() + 2.1

    def defer(self, seconds):
        with self.lock:
            self.ready = max(self.ready, monotonic() + seconds)


PACERS = {f"openai/gpt-oss-{size}": TokenPacer() for size in ("20b", "120b")}


@dataclass(frozen=True)
class HybridChat:
    vision: object
    token: SecretStr = field(repr=False)
    model: str = "openai/gpt-oss-120b"
    callbacks: list = field(default_factory=list)
    schema: object = None

    def model_copy(self, *, update):
        return replace(self, **update)

    def with_structured_output(self, schema, *, method):
        if method != "json_schema":
            raise ValueError("Only JSON schema is supported")
        return replace(self, schema=schema)

    def media(self):
        return self.vision.model_copy(update={"callbacks": self.callbacks})

    def invoke(self, messages):
        prompt = []
        for message in messages:
            if isinstance(message, dict):
                role, content = message["role"], message["content"]
            else:
                role = {"human":"user", "ai":"assistant"}.get(message.type, message.type)
                content = message.content
            if not isinstance(content, str):
                raise ValueError("Groq route accepts text only")
            prompt.append({"role": role, "content": content})
        payload = dict(model=self.model, messages=prompt, reasoning_effort="low", temperature=0)
        if self.schema is not None:
            schema = self.schema if isinstance(self.schema, dict) else self.schema.model_json_schema()
            payload["response_format"] = {"type":"json_schema", "json_schema":{
                "name":schema.get("title", "Response"),
                "strict":schema.get("additionalProperties") is False, "schema":schema}}
        request = Request("https://api.groq.com/openai/v1/chat/completions",
                          data=json.dumps(payload).encode(), headers={
                              "Authorization":"Bearer " + self.token.get_secret_value(),
                              "Content-Type":"application/json", "User-Agent":"campaign-budget-agent/1"})
        pacer = PACERS[self.model]
        for attempt in range(6):
            pacer.reserve()
            try:
                return self._send(request)
            except SchemaError:
                if self.schema is None or attempt or len(prompt) == 0:
                    raise
                payload["response_format"] = {"type": "json_object"}
                prompt.insert(0, {"role":"system", "content":"Output only JSON conforming to " +
                               json.dumps(schema, separators=(",", ":"))})
                request.data = json.dumps(payload).encode()
            except GroqLimit as exc:
                if attempt == 5:
                    raise
                pacer.defer(float(str(exc)))

    def _send(self, request):
        record = {"model": self.model, "input": None, "output": None}
        try:
            with urlopen(request, timeout=75) as response:
                result = json.load(response)
            counts = result.get("usage") or {}
            record.update(input=counts.get("prompt_tokens"), output=counts.get("completion_tokens"))
            text = result["choices"][0]["message"]["content"]
            if not text:
                raise GroqError("Empty Groq completion")
            if self.schema is None:
                return AIMessage(content=text)
            if isinstance(self.schema, dict):
                return json.loads(text)
            return self.schema.model_validate_json(text)
        except HTTPError as exc:
            record["error"] = f"HTTP {exc.code}"
            if exc.code == 400:
                raise SchemaError("Groq rejected structured response") from None
            if exc.code == 429:
                detail = exc.read().decode(errors="replace").lower()
                if "tokens per day" in detail or "requests per day" in detail or "tpd" in detail:
                    raise GroqError("Groq daily quota reached") from None
                delay = exc.headers.get("retry-after","")
                match = re.search(r"try again in ([0-9.]+)s", detail)
                wait = float(delay) if delay.isdigit() else float(match[1]) if match else 30
                raise GroqLimit(str(min(wait + 2, 90))) from None
            raise GroqError(f"Groq HTTP {exc.code}") from None
        except (URLError, TimeoutError) as exc:
            record["error"] = type(exc).__name__
            raise GroqError("Groq connection failed") from None
        finally:
            for cb in self.callbacks:
                if hasattr(cb, "record_call"):
                    cb.record_call(record)
