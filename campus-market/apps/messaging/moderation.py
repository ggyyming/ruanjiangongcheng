from pathlib import Path

from django.core.exceptions import ValidationError

SENSITIVE_WORDS_PATH = Path(__file__).resolve().with_name("sensitive_words.txt")


def validate_message_body(*, body: str) -> None:
    """检查消息正文是否包含敏感词。"""
    normalized_body = body.casefold()
    with SENSITIVE_WORDS_PATH.open(encoding="utf-8") as word_file:
        for raw_line in word_file:
            word = raw_line.strip()
            if word and word.casefold() in normalized_body:
                raise ValidationError("消息包含敏感词，请修改后发送", code="sensitive_word")
    return None
