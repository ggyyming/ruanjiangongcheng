"""阅读层只整理显示方式，保留每一处原文片段的序号和位置。"""

import re

from .profiles import heading, is_heading

LIST = re.compile(r"^(?:[-*+•●▪]\s*|[（(]\d+[)）]|\d+[.、)）]\s+|[①-⑳])")
DIVIDER = re.compile(r"^\s*\|?(?:\s*:?-{3,}:?\s*\|)+\s*:?-{3,}:?\s*\|?\s*$")


def paragraphs(text):
    # 同一原文片段内仅换行，不改写文字。按句号、分号或枚举分块。
    parts = []
    for line in text.splitlines():
        if not line.strip():
            continue
        if len(line) < 110 and not re.search(r"[（(]\d+[)）]|[①-⑳]|[；;]\s*\d", line):
            parts.append(line)
            continue
        chunk = ""
        for sentence in re.split(r"(?<=[。！？；;])|(?=[（(]\d+[)）]|[①-⑳])", line):
            if chunk and (
                len(chunk) >= 100 or LIST.match(sentence.strip()) or chunk.endswith(("；", ";"))
            ):
                parts.append(chunk)
                chunk = ""
            chunk += sentence
        if chunk:
            parts.append(chunk)
    return [part[start : start + 240] for part in parts for start in range(0, len(part), 240)]


def reading_view(segments, sections):
    rows = []
    outline = []
    titles = set(sections)
    for seg in segments:
        index = seg["index"]
        text = seg["text"].strip()
        row = {"index": index, "location": seg["location"], "kind": "text"}
        if (is_heading(seg) and not LIST.match(text)) or (
            len(text) <= 88 and heading(text) in titles
        ):
            label = text.strip("# ").strip("*") or text
            row.update(kind="title", parts=[label])
            outline.append((index, label))
        elif text.startswith("|") and text.endswith("|") and text.count("|") >= 2:
            if DIVIDER.fullmatch(text):
                row["kind"] = "divider"
            else:
                row.update(kind="cells", parts=[cell.strip() for cell in text[1:-1].split("|")])
        else:
            if LIST.match(text) or seg.get("list_item"):
                row["kind"] = "point"
            row["parts"] = paragraphs(seg["text"])
        rows.append(row)
    if len(outline) < 2:
        outline = [
            (row["index"], f"{row['location']}起 · {segments[i]['text'].strip()[:20]}")
            for i, row in enumerate(rows)
            if i % 8 == 0
        ]
    elif rows and outline[0][0] != rows[0]["index"]:
        outline.insert(0, (rows[0]["index"], "开头"))
    return rows, outline
