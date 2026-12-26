"""按文档本身的标题、章节和内容选择标准，引用其他文档的正文不参与标题判定。"""

import re

from django.core.exceptions import ValidationError
from django.db.models import Q

from .models import Standard

NAMES = {
    "srs": "需求规格说明书",
    "ai": "AI 智能体使用验证报告",
    "quality": "需求分析质量验证报告",
    "design": "软件设计说明书",
    "test": "软件测试报告",
    "summary": "项目总结报告",
    "general": "通用文档",
}
SECTIONS = {
    "srs": [
        "背景、目标与范围",
        "角色与权限",
        "功能需求与用例",
        "业务规则与待确认项",
        "术语、数据与状态",
        "质量要求",
        "验收标准与需求追踪",
        "来源、版本与限制",
    ],
    "ai": ["基本信息与工具使用", "关键任务与人机交互记录", "智能体任务约束与执行记录", "证据索引"],
    "quality": [
        "提交信息",
        "关键事实与业务规则确认",
        "图模型的提交",
        "状态转换说明表",
        "场景走查",
        "原型走查与验证结果",
        "问题处理与复核",
        "成员贡献与人工责任",
    ],
    "design": ["架构设计", "模块设计", "接口设计", "数据设计"],
    "test": ["测试范围", "测试环境", "测试用例", "测试结果", "缺陷与结论"],
    "summary": ["项目目标", "完成情况", "问题与反思", "后续计划"],
    "general": [],
}
TITLES = {
    "ai": r"(?:AI|人工智能|智能体).{0,12}使用(?:验证)?报告",
    "quality": r"需求(?:分析)?质量(?:验证|检查|评估)报告",
    "test": r"测试(?:总结)?报告",
    "summary": r"项目(?:结项|总结)",
    "design": r"(?:概要|详细|系统|软件|架构)设计(?:说明书|文档|报告)?",
    "srs": r"需求(?:规格|说明书|分析报告|文档)$|需求规格说明书|\bSRS\b",
}
HEADING = re.compile(
    r"^(?:#{1,6}\s*|(?:[A-Z]\.)?\d+(?:\.\d+)*(?:[.、)）]|\s)+|第[一二三四五六七八九十\d]+[章节]\s*|[一二三四五六七八九十]+、)"
)


def heading(text):
    return HEADING.sub("", text.strip().lstrip("#").strip()).strip(" *#")


def detect(segments):
    first = [s["text"].strip() for s in segments[:80]]
    for i, text in enumerate(first[:3]):
        if i and not text.startswith("#"):
            continue
        if (
            len(text) > 72
            or text.startswith(("|", ">", "参考", "参见", "引用", "详见"))
            or re.search(r"[。；：，]|\]\(", text)
        ):
            continue
        for key, pattern in TITLES.items():
            if re.search(pattern, re.sub(r"\s", "", heading(text)), re.I):
                return key, "标题匹配「" + text.lstrip("# ") + "」"
    titles = [
        text
        for text in first
        if len(text) <= 64
        and (HEADING.match(text) or any(text in names for names in SECTIONS.values()))
    ]
    for key, sections in SECTIONS.items():
        if sum(any(heading(title).startswith(name) for title in titles) for name in sections) >= 2:
            return key, "多项章节标题与该标准相符"
    if any(re.match(r"^(?:#+\s*)?TPL-0[1-8]\b", x) for x in first):
        return "srs", "含需求模板标题"
    return "general", "未识别出稳定结构，使用通用检查，不强制要求特定章节"


def available(course):
    return Standard.objects.filter(Q(course=course) | Q(course=None), active=True).order_by("-pk")


def choices(course):
    return [
        ("auto", "自动识别文档类型"),
        *NAMES.items(),
        *[
            (f"custom-{s.pk}", f"{'本班' if s.course_id else '公共'} · {s.name} / #{s.pk}")
            for s in available(course)
        ],
    ]


def profile(segments, choice="auto", course=None):
    key = choice
    reason = "手动指定"
    if key == "auto":
        key, reason = detect(segments)
    if key in NAMES:
        return dict(key=key, name=NAMES[key], sections=SECTIONS[key], reason=reason)
    if course and re.fullmatch(r"custom-\d{1,18}", key):
        standard = available(course).filter(pk=int(key[7:])).first()
        if standard:
            return dict(
                key=key,
                name=standard.name,
                sections=standard.sections,
                reason="本班标准" if standard.course_id else "公共标准",
            )
    raise ValidationError("该审查标准不可用，请重新选择。")


def section_map(spec):
    prefix = {"ai": "B.", "quality": "A.", "srs": "TPL-"}.get(spec["key"], "S-")
    return {
        prefix + (f"{n:02d}" if prefix.endswith("-") else str(n)): section
        for n, section in enumerate(spec["sections"], 1)
    }
