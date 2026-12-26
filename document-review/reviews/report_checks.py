"""文档内容检查。每类发现保留原始片段，未匹配到的章节不虚构位置。"""

import re

from .profiles import HEADING, heading, section_map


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


def structure(segments, spec):
    names = section_map(spec)
    aliases = {
        "架构设计": ["系统架构", "总体架构"],
        "数据设计": ["数据库设计", "数据结构"],
        "测试结果": ["执行结果"],
        "缺陷与结论": ["测试结论"],
        "问题与反思": ["经验教训"],
    }
    positions = {}
    for i, s in enumerate(segments):
        text = heading(s["text"])
        if len(text) > 80:
            continue
        for code, name in names.items():
            candidates = [name]
            if not spec["key"].startswith("custom-"):
                candidates.extend(aliases.get(name, []))
            if text in candidates or (
                HEADING.match(s["text"])
                and any(text.startswith((c + "（", c + " ", c + "(")) for c in candidates)
            ):
                positions.setdefault(code, i)
    boundaries = set(positions.values())
    for code, name in names.items():
        if code not in positions:
            yield finding(
                "template",
                f"未找到「{name}」",
                f"没有识别到「{name}」对应的章节标题。",
                "若已有相关内容，请核对标题或所选标准。否则补充这一节的正文。",
                [],
                "check",
                code,
            )
        else:
            i = positions[code]
            if i + 1 == len(segments) or i + 1 in boundaries:
                yield finding(
                    "content",
                    f"「{name}」只有标题",
                    "标题之后未找到正文。",
                    "在本节补充可核查的内容或说明不适用的理由。",
                    [segments[i]],
                    "high",
                    code,
                )


def content(segments, spec):
    key = spec["key"]
    if key in {"ai", "quality"}:
        empty = re.compile(
            r"^[-*•\s]*(小组编号|项目名称|成员名单|提交阶段|报告日期|提交日期|提交版本号|负责人|班级)[：:]\s*(?:待填|未填|待补充)?\s*$"
        )
        fields = [(m[1], s) for s in segments if (m := empty.match(s["text"]))]
        if fields:
            yield finding(
                "content",
                "基本信息未填写",
                "、".join(dict.fromkeys(n for n, _ in fields)) + "缺少实际值。",
                "按本次提交记录补齐信息，日期以实际提交日为准。",
                [s for _, s in fields],
                "high",
            )
    if key == "ai":
        operator = []
        column = None
        for s in segments:
            if not s["text"].strip().startswith("|"):
                column = None
                continue
            row = [
                c.strip() for c in s["text"].strip().removeprefix("|").removesuffix("|").split("|")
            ]
            if "操作者" in row:
                column = row.index("操作者")
            elif column is not None and column < len(row) and not row[column]:
                operator.append(s)
            elif row[0].startswith("操作者") and re.search(
                "本人填写|自行补充|待填|未填", s["text"]
            ):
                operator.append(s)
        if operator:
            yield finding(
                "content",
                "工具或任务记录缺少操作者",
                "操作者一栏留空或仍为填写提示。",
                "逐项填写实际操作者，并区分执行人和复核人。",
                operator,
                "high",
            )
        checks = [
            (
                "工具版本未记录",
                r"^\|[^|]+\|\s*未记录\s*\|",
                "版本栏标记为未记录。",
                "从实际调用记录核对工具或模型版本。无记录时注明无法追溯，避免臆填。",
            ),
            (
                "原始证据归档待核对",
                r"(?:尚未|未能).{0,20}(?:证据归档|对话导出)",
                "报告说明原始记录尚不完整。",
                "核对索引中的材料是否可访问，并标明仅有摘要的条目。",
            ),
            (
                "独立核验范围待核对",
                r"^\|\s*独立核验[^|]*\|.*(?:尚未|未提供|未取得|未完成|未进行|没有提供)",
                "部分任务的核验记录仍有限制。",
                "区分已执行的检查与未验证的功能，补充核验人、方法及观察结果。",
            ),
            (
                "适用性尚未确定",
                r"^适用状态[：:]\s*待核实",
                "原文将适用状态标记为待核实。",
                "先核实适用条件，再附执行记录或写明不适用的依据。",
            ),
        ]
        for title, pattern, reason, fix in checks:
            refs = [s for s in segments if re.search(pattern, s["text"])]
            if refs:
                yield finding("trace", title, reason, fix, refs, "check")
    if key in {"ai", "quality", "test"}:
        missing = [
            s
            for s in segments
            if re.search(
                r"(?:预期结果|实际结果|复核结论|核验结果|证据位置)[：:]\s*(?:待填|待补充|未记录)?\s*$",
                s["text"],
            )
        ]
        if missing:
            yield finding(
                "trace",
                "验证记录缺少依据",
                "结果或证据位置仍未填写。",
                "补齐实际观察结果和可访问的证据位置。",
                missing,
                "high",
            )
    placeholders = [
        s
        for s in segments
        if re.search(r"(?:\bTODO\b|\bTBD\b|【待补充】|^\s*待填(?:写)?\s*$)", s["text"], re.I)
    ]
    if placeholders:
        yield finding(
            "content",
            "正文仍有占位标记",
            "发现尚未替换的草稿标记。",
            "补齐实际内容或说明未决原因。",
            placeholders,
        )


def conflicts(segments):
    # ponytail: 本地只提示同一序号出现相反结果，复杂条件差异留给人工核对。
    outcomes = {}
    for s in segments:
        for m in re.finditer(
            r"(第[一二三四五六七八九十\d]+[条次笔件])(?:申请|请求|提交|登记)?(?:必须|应当|应)(成功|通过|允许|拒绝|失败)",
            s["text"],
        ):
            outcomes.setdefault(m[1], {}).setdefault(m[2] in ("拒绝", "失败"), s)
    for ordinal, pair in outcomes.items():
        if len(pair) == 2:
            yield finding(
                "conflict",
                f"「{ordinal}」的处理结果可能冲突",
                "一处要求成功或通过，另一处要求拒绝或失败。",
                "核对两处的前置条件。若条件相同，统一规则与验收预期，否则补充各自的适用范围。",
                list({s["index"]: s for s in pair.values()}.values()),
                "high",
            )
