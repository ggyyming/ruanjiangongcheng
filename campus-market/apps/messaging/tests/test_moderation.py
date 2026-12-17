import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from django.core.exceptions import ValidationError

from apps.messaging import moderation


class ValidateMessageBodyTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp_dir.cleanup)
        self.word_path = Path(self.temp_dir.name) / "sensitive_words.txt"
        self.word_path.write_text("  测试禁词  \n\nDemoWord\n   \n", encoding="utf-8")
        patcher = patch.object(moderation, "SENSITIVE_WORDS_PATH", self.word_path)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_normal_body_returns_none(self):
        self.assertIsNone(moderation.validate_message_body(body="这是一条正常消息"))
        self.assertIsNone(moderation.validate_message_body(body="\n  \n"))

    def test_chinese_word_inside_sentence_is_rejected(self):
        with self.assertRaises(ValidationError) as context:
            moderation.validate_message_body(body="包含测试禁词的句子")

        self.assertEqual(context.exception.code, "sensitive_word")
        self.assertEqual(context.exception.messages, ["消息包含敏感词，请修改后发送"])

    def test_english_match_ignores_case(self):
        with self.assertRaises(ValidationError):
            moderation.validate_message_body(body="请看 dEmOwOrD 这个词")

    def test_word_list_is_read_on_each_call(self):
        self.word_path.write_text("新禁词\n", encoding="utf-8")

        with self.assertRaises(ValidationError):
            moderation.validate_message_body(body="这里出现新禁词")

    def test_missing_word_list_is_not_silently_allowed(self):
        with patch.object(
            moderation,
            "SENSITIVE_WORDS_PATH",
            self.word_path.with_name("missing.txt"),
        ):
            with self.assertRaises(OSError):
                moderation.validate_message_body(body="正常消息")
