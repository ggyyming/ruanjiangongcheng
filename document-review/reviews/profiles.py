"""只接受教师选择的模板。已提交的版本使用任务中的快照。"""

import re

from django.core.exceptions import ValidationError
from django.db.models import Q

from .models import Standard

GENERAL = "通用检查"
HEADING = re.compile(
    r"^(?:#{1,6}\s*|(?:[A-Z]\.)?\d+(?:\.\d+)*(?:[.、)）]|\s)+|第[一二三四五六七八九十\d]+[章节]\s*|[一二三四五六七八九十]+、)"
)


def heading(text):
    return HEADING.sub("", text.strip().lstrip("#").strip()).strip(" *#")


def is_heading(segment):
    text = segment["text"].strip()
    return bool(
        segment.get("heading")
        or (len(text) <= 88 and HEADING.match(text) and not text.endswith(("。", "；", "！", "？")))
    )


def available(course):
    return Standard.objects.filter(Q(course=course) | Q(course=None), active=True).order_by("-pk")


def choices(course):
    return [
        ("general", GENERAL + "（不套模板）"),
        *[
            (f"custom-{s.pk}", f"{'本班' if s.course_id else '公共'} · {s.name} / #{s.pk}")
            for s in available(course)
        ],
    ]


def selected(course, choice):
    if choice == "general":
        return None
    if re.fullmatch(r"custom-\d{1,18}", choice):
        standard = available(course).filter(pk=int(choice[7:])).first()
        if standard:
            return standard
    raise ValidationError("模板不可用，请重新选择。")


def profile(course, choice=None):
    standard = (
        available(course).filter(classtemplate__course=course).first()
        if choice is None
        else selected(course, choice)
    )
    if not standard:
        return dict(key="general", name=GENERAL, sections=[], reason="未套用章节模板")
    return dict(
        key=f"custom-{standard.pk}",
        name=standard.name,
        sections=standard.sections,
        reason="班级默认模板" if choice is None else "教师为本版指定",
    )
