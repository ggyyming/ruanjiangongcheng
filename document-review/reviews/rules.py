"""本地审查规则（B 包，不接入外部 AI）。

输入为 A 提供的有序片段列表：{"index": 1, "location": "第 1 行", "text": "…"}。
输出候选字典列表：{"category", "title", "explanation", "template_ref", "evidence"}。

规则口径（TPL-COURSE-01 v0.1 与任务书固定文本表）：
- 章节缺项：接受明确的内容位置映射，不只匹配标题字面；缺项只引用模板编号，
  不编造行号；空标题提示内容待补充；不适用缺理由单独提示，有理由交人工核对。
- 模糊表述：命中“尽快、适当、及时、友好”。
- 验收条件缺失：有编号的需求（R-01、DR-R-01）无同条验收，也找不到按编号
  关联的验收依据；不用其他编号的依据抵消。
- 术语不一致：同一版本同时出现“学生/读者”或“教师/老师”的一对，附全部位置。
- 人工核对：未编号的需求语句或无法识别的结构，不擅自判定质量合格。
"""

import re

TEMPLATE_SECTIONS = [
    ("TPL-01", ("背景", "目标", "范围")),
    ("TPL-02", ("角色", "权限")),
    ("TPL-03", ("功能需求", "用例")),
    ("TPL-04", ("业务规则", "待确认")),
    ("TPL-05", ("术语", "数据", "状态")),
    ("TPL-06", ("质量要求",)),
    ("TPL-07", ("验收标准", "需求追踪")),
    ("TPL-08", ("来源", "版本", "限制")),
]

VAGUE_WORDS = ("尽快", "适当", "及时", "友好")
TERM_PAIRS = (("学生", "读者"), ("教师", "老师"))
REQUIREMENT_ID = re.compile(r"(?<![A-Za-z0-9_-])(?:DR-)?R-\d+(?![A-Za-z0-9_-])")
HEADING_NUMBER = re.compile(r"^\s*#+\s*|\s*$")
MAPPING = re.compile(
    r"TPL-0*(\d)\s*(?:见|参见|详见|对应|映射至|位于)\s*第?\s*([0-9一二三四五六七八九十]+)\s*[节章]?"
)
SECTION_TITLE = re.compile(r"^\s*(?:#+\s*)?(?:\d+[.、)）\s]+)?(.{0,40}?)\s*(?:（TPL-0\d）)?\s*$")
NOT_APPLICABLE = re.compile(r"不适用")

# 未编号需求语句：以要求性动词开头且不含任何需求编号
UNNUMBERED_REQUIREMENT = re.compile(r"^\s*(?:需要|需求|要求|系统应|必须|应当|应|不得)")


def _strip_heading(text):
    return HEADING_NUMBER.sub("", text).strip(" -–—")


def _heading_keywords(text):
    """去掉编号与标记后返回标题文字；空字符串表示不是标题行。"""
    match = SECTION_TITLE.match(text)
    if not match:
        return ""
    title = _strip_heading(text)
    return title if len(title) <= 40 else ""


def _is_heading(text):
    stripped = _strip_heading(text)
    if not stripped or len(stripped) > 40:
        return False
    return bool(SECTION_TITLE.match(text)) and (
        text.lstrip().startswith("#")
        or re.match(r"^\s*TPL-0[1-8](?!\d)", text)
        and not MAPPING.search(text)
        or re.match(r"^\s*\d+[.、)）\s]", text)
        or re.match(r"^\s*第\s*[一二三四五六七八九十\d]+\s*[节章]", text)
    )


def _evidence(segments):
    return [
        {"index": seg["index"], "location": seg["location"], "text": seg["text"]}
        for seg in segments
    ]


def _match_section(segments, matches):
    """第一个匹配标题后、下个标题前至少有一段非空正文。"""
    heading = None
    for segment in segments:
        text = segment["text"]
        if _is_heading(text):
            if heading is not None:
                break
            if matches(text):
                heading = segment
        elif heading is not None and text.strip() and not MAPPING.search(text):
            return heading, True
    return heading, False


def _find_mapping_target(segments, target_number):
    pattern = re.compile(rf"^\s*#*\s*(?:第\s*)?{target_number}(?:\s*[节章.、)）]|\s+|$)")
    _, has_body = _match_section(segments, pattern.match)
    return has_body


def _section_issues(segments):
    issues = []
    for template_ref, keywords in TEMPLATE_SECTIONS:
        number = template_ref[-1]
        reference = re.compile(rf"TPL-0*{number}(?!\d)")

        def matches(text):
            title = _heading_keywords(text)
            return all(keyword in title for keyword in keywords) or (
                reference.search(title) and not MAPPING.search(title)
            )

        heading, content = _match_section(segments, matches)
        if heading is not None:
            if not content:
                heading_title = _strip_heading(heading["text"])
                issues.append(
                    {
                        "category": "template",
                        "title": f"内容待补充：{template_ref}",
                        "explanation": f"只有“{heading_title}”标题，没有实质内容。",
                        "template_ref": template_ref,
                        "evidence": _evidence([heading]),
                    }
                )
            continue
        mapping = next(
            (
                (seg, match.group(2))
                for seg in segments
                for match in MAPPING.finditer(seg["text"])
                if match.group(1) == number
            ),
            None,
        )
        if mapping and _find_mapping_target(segments, mapping[1]):
            continue
        issues.append(
            {
                "category": "template",
                "title": f"缺少内容项：{template_ref}",
                "explanation": "映射目标不可定位或没有内容。"
                if mapping
                else "未找到对应章节或内容位置映射。",
                "template_ref": template_ref,
                "evidence": _evidence([mapping[0]]) if mapping else [],
            }
        )
    # 不适用声明：缺理由单独提示；有理由交人工核对
    for segment in segments:
        if NOT_APPLICABLE.search(segment["text"]):
            after = segment["text"].split("不适用", 1)[1].strip(" ：:，,。")
            if len(after) >= 2:
                issues.append(
                    {
                        "category": "manual",
                        "title": "不适用内容需人工核对",
                        "explanation": f"内容声明不适用并给出了说明“{after}”，适用性由人工复核。",
                        "template_ref": "",
                        "evidence": _evidence([segment]),
                    }
                )
            else:
                issues.append(
                    {
                        "category": "template",
                        "title": "不适用说明缺少理由",
                        "explanation": "内容声明不适用，但未提供理由。",
                        "template_ref": "",
                        "evidence": _evidence([segment]),
                    }
                )
    return issues


def _vague_issues(segments):
    issues = []
    for word in VAGUE_WORDS:
        for segment in segments:
            if word in segment["text"]:
                issues.append(
                    {
                        "category": "vague",
                        "title": f"模糊表述：“{word}”",
                        "explanation": f"原文出现可能影响理解和验收的模糊表述“{word}”。",
                        "template_ref": "",
                        "evidence": _evidence([segment]),
                    }
                )
    return issues


def _has_acceptance(text):
    marker = re.search(r"验收(?:条件|标准|依据)?", text)
    if not marker:
        return False
    content = REQUIREMENT_ID.sub("", text[marker.end() :])
    return bool(re.search(r"[^\W_]", content))


def _acceptance_issues(segments):
    issues = []
    ids = {}
    for segment in segments:
        for match in REQUIREMENT_ID.finditer(segment["text"]):
            ids.setdefault(match.group(0), []).append(segment)
    for requirement_id, segments_with_id in ids.items():
        if any(_has_acceptance(seg["text"]) for seg in segments_with_id):
            continue
        issues.append(
            {
                "category": "acceptance",
                "title": f"需求 {requirement_id} 缺少验收条件",
                "explanation": "该编号需求没有同条验收条件，也未找到按编号关联的验收依据。",
                "template_ref": "",
                "evidence": _evidence(segments_with_id),
            }
        )
    return issues


def _term_issues(segments):
    issues = []
    for term_a, term_b in TERM_PAIRS:
        a_segments = [seg for seg in segments if term_a in seg["text"]]
        b_segments = [seg for seg in segments if term_b in seg["text"]]
        if a_segments and b_segments:
            note = f"同一版本同时出现“{term_a}”与“{term_b}”，不自动认定同义，请人工核对。"
            issues.append(
                {
                    "category": "term",
                    "title": f"术语不一致：“{term_a}”/“{term_b}”",
                    "explanation": note,
                    "template_ref": "",
                    "evidence": _evidence(a_segments + b_segments),
                }
            )
    return issues


def _manual_issues(segments):
    issues = []
    for segment in segments:
        text = segment["text"].strip()
        if not text or _is_heading(segment["text"]):
            continue
        if REQUIREMENT_ID.search(text):
            continue
        if UNNUMBERED_REQUIREMENT.match(text):
            issues.append(
                {
                    "category": "manual",
                    "title": "未编号需求需人工核对",
                    "explanation": "该语句像需求描述但没有需求编号，结构无法识别，请人工核对。",
                    "template_ref": "",
                    "evidence": _evidence([segment]),
                }
            )
    return issues


def run_rules(segments):
    """对一组片段运行全部本地规则，返回候选字典列表。"""
    segments = list(segments)
    issues = []
    issues.extend(_section_issues(segments))
    issues.extend(_vague_issues(segments))
    issues.extend(_acceptance_issues(segments))
    issues.extend(_term_issues(segments))
    issues.extend(_manual_issues(segments))
    return issues
