import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch
from urllib.error import HTTPError

from langchain_core.messages import HumanMessage
from pydantic import SecretStr, BaseModel, ValidationError
from evaluation.report import Usage, save_reports
from groq_text import HybridChat, GroqError
from model import media_client


class Fields(BaseModel):
    creative_review: bool


class HybridTests(unittest.TestCase):
    def setUp(self):
        self.usage = Usage()
        self.chat = HybridChat(Mock(), SecretStr("private-test-value"), callbacks=[self.usage])

    @patch("groq_text.urlopen")
    def test_text_and_cost(self, post):
        post.return_value = io.BytesIO(json.dumps({
            "choices":[{"message":{"content": json.dumps({"creative_review": True})}}],
            "usage":{"prompt_tokens":1000, "completion_tokens":100}}).encode())
        result = self.chat.with_structured_output(Fields, method="json_schema").invoke([HumanMessage(content="test")])
        self.assertTrue(result.creative_review)
        body = json.loads(post.call_args.args[0].data)
        self.assertEqual(body["messages"][0]["role"], "user")
        self.assertEqual(body["response_format"]["type"], "json_schema")
        self.assertNotIn("private-test-value", repr(self.chat) + str(body))
        with tempfile.TemporaryDirectory() as d:
            save_reports(Path(d), [dict(case_id="test", verdict="PASS", calls=self.usage.calls, errors=[], review="")])
            self.assertIn("0.000401", (Path(d)/"usage_report.md").read_text())

    @patch("groq_text.urlopen")
    def test_media(self, post):
        with self.assertRaises(ValueError):
            self.chat.invoke([HumanMessage(content=[{"type":"image_url","image_url":"test"}])])
        post.assert_not_called()
        self.assertIs(media_client(self.chat), self.chat.vision.model_copy.return_value)
        self.chat.vision.model_copy.assert_called_once_with(update={"callbacks":[self.usage]})

    @patch("groq_text.urlopen")
    def test_review_and_malformed_response(self, post):
        post.side_effect = [io.BytesIO(json.dumps({"choices":[{"message":{"content":text}}]}).encode())
                            for text in ["PASS", "{}"]]
        self.assertEqual(self.chat.invoke([{"role":"user", "content":"check"}]).text, "PASS")
        with self.assertRaises(ValidationError):
            self.chat.with_structured_output(Fields, method="json_schema").invoke([])

    @patch("groq_text.urlopen")
    def test_redact_errors(self, post):
        post.side_effect = HTTPError("test", 401, "private-test-value", {}, None)
        with self.assertRaisesRegex(GroqError, "^Groq HTTP 401$"):
            self.chat.invoke([])
        self.assertNotIn("private-test-value", str(self.usage.calls))
