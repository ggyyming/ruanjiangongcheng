import json
from unittest.mock import patch

from django.test import SimpleTestCase

from . import deepseek


class DeepSeekTests(SimpleTestCase):
    def setUp(self):
        self.conn = self.enterContext(patch.object(deepseek, "HTTPSConnection")).return_value
        self.response = self.conn.getresponse.return_value
        self.response.status = 200
        self.segments = [{"index": 1, "text": "尽快答复", "location": "第 1 行", "name": "private"}]
        self.issue = {
            "category": "模糊表述",
            "evidence": [{"index": 1, "quote": "尽快"}],
            "reason": "未指明时限",
            "suggestion": "明确时限",
        }

    def reply(self, content, finish="stop"):
        self.response.read.return_value = json.dumps(
            {
                "model": "returned-model",
                "choices": [{"finish_reason": finish, "message": {"content": content}}],
            }
        ).encode()

    def test_request_and_verified_evidence(self):
        missing = dict(self.issue, category="章节缺项", template="TPL-06", evidence=[])
        self.reply(json.dumps({"issues": [self.issue, missing]}))
        model, issues = deepseek.review(self.segments, "test-key", "srs")
        self.assertEqual(model, "returned-model")
        self.assertEqual(issues[0]["evidence"][0]["location"], "第 1 行")
        self.assertEqual(issues[1]["template"], "TPL-06")
        self.conn.request.assert_called_once()
        args, kwargs = self.conn.request.call_args
        self.assertEqual(args, ("POST", "/chat/completions"))
        self.assertEqual(kwargs["headers"]["Authorization"], "Bearer test-key")
        data = json.loads(kwargs["body"])
        self.assertEqual(data["model"], "deepseek-flash")
        self.assertEqual(data["response_format"], {"type": "json_object"})
        self.assertEqual(
            json.loads(data["messages"][1]["content"]), [{"index": 1, "text": "尽快答复"}]
        )

    def test_reject_before_sending(self):
        for text in (" ", "中" * 40_000):
            with self.assertRaises(deepseek.ReviewError):
                deepseek.review([{"index": 1, "text": text}], "test-key")
        with self.assertRaises(deepseek.ReviewError):
            deepseek.review(self.segments, "")
        self.conn.request.assert_not_called()

    def test_no_retry_on_transport_or_api_failure(self):
        self.response.status = 429
        with self.assertRaisesRegex(deepseek.ReviewError, "429"):
            deepseek.review(self.segments, "test-key")
        self.conn.request.assert_called_once()
        self.conn.reset_mock()
        self.conn.getresponse.side_effect = TimeoutError("test-key")
        with self.assertRaises(deepseek.ReviewError) as error:
            deepseek.review(self.segments, "test-key")
        self.assertNotIn("test-key", str(error.exception))
        self.conn.request.assert_called_once()

    def test_bad_evidence_rejects_whole_result(self):
        for change in [
            {"category": "其他"},
            {"category": "逻辑冲突"},
            {"evidence": [{"index": 2, "quote": "尽快"}]},
            {"evidence": [{"index": 1, "quote": "虚构"}]},
            {"category": "章节缺项", "template": "TPL-09", "evidence": []},
            {"category": "术语不一致"},
        ]:
            self.reply(json.dumps({"issues": [self.issue, self.issue | change]}))
            with self.assertRaises(deepseek.ReviewError):
                deepseek.review(self.segments, "test-key")

    def test_incomplete_response_is_not_zero_issues(self):
        empty = '{"issues":[]}'
        for content, finish in [("  ", "stop"), ("{}", "stop"), (empty, "length")]:
            self.reply(content, finish)
            with self.assertRaises(deepseek.ReviewError):
                deepseek.review(self.segments, "test-key")
        self.reply(empty)
        self.assertEqual(deepseek.review(self.segments, "test-key")[1], [])

    def test_limit_includes_serialized_structure(self):
        segments = [{"index": 1, "text": "a"}]
        segments[0]["text"] += "a" * (120000 - len(deepseek.serialize(segments).encode()))
        self.assertEqual(len(deepseek.prepare(segments).encode()), 120000)
        segments[0]["text"] += "a"
        with self.assertRaises(deepseek.ReviewError):
            deepseek.prepare(segments)

    def test_report_template_and_duplicate_evidence(self):
        missing = dict(self.issue, category="章节缺项", template="B.2", evidence=[])
        self.reply(json.dumps({"issues": [missing, missing]}))
        self.assertEqual(len(deepseek.review(self.segments, "key", "ai")[1]), 1)
        with self.assertRaises(deepseek.ReviewError):
            deepseek.review(self.segments, "key", "custom-12")
        self.assertNotIn("custom-12", self.conn.request.call_args.kwargs["body"].decode())
