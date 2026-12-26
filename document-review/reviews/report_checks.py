"""仅对教师指定的章节检查标题及正文。"""

from .profiles import heading, is_heading
from .reading import LIST


def finding(category, title, reason, fix, refs, priority="normal", ref=""):
    return dict(
        category=category,
        title=title,
        explanation=reason,
        suggestion=fix,
        evidence=refs,
        priority=priority,
        template_ref=ref,
    )


def structure(segments, sections):
    if not sections:
        return
    matched = {}
    filled = set()
    current = None
    level = 0
    for seg in segments:
        text = seg["text"].strip()
        name = heading(text) if len(text) <= 100 else ""
        if name in sections:
            current = name
            matched[name] = seg
            level = len(text) - len(text.lstrip("#"))
        elif is_heading(seg) and not LIST.match(text):
            if current and len(text) - len(text.lstrip("#")) <= level:
                current = None
        elif current and text.strip(" |:-—*#"):
            filled.add(current)
    missing = [title for title in sections if title not in matched]
    if missing:
        names = "、".join(missing)
        yield finding(
            "template",
            f"未匹配到 {len(missing)} 个章节" if matched else "未匹配到模板章节",
            "待核对的标题为" + names[:440] + ("…" if len(names) > 440 else "") + "。",
            "先核对模板及标题用词，再确认是否漏写。可直接阅读正文。",
            [],
            "check",
        )
    for name, seg in matched.items():
        if name not in filled:
            yield finding(
                "content",
                f"「{name}」下未找到正文",
                "本节仅识别到标题。",
                "核对正文位置，必要时补充该节内容。",
                [seg],
            )
