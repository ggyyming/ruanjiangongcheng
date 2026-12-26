import os
import uuid

from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.http import Http404, HttpResponseBadRequest
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_http_methods

from classroom.models import User, Work
from reviews.profiles import NAMES, profile
from submissions.models import DocumentVersion
from test_console import api

from . import deepseek
from .models import Review


@login_required
@require_http_methods(["GET", "POST"])
def work_review(request, work_id):
    user = request.user
    if not hasattr(request, "is_impersonating") or not hasattr(request, "real_user"):
        raise PermissionDenied
    if request.is_impersonating or request.real_user != user:
        api.audit(
            request, action="ai_review", object_type="work", object_id=work_id, outcome="denied"
        )
        raise PermissionDenied
    if user.role != User.Role.TEACHER:
        raise PermissionDenied
    work = get_object_or_404(Work, pk=work_id, group__teaching_class__teacher=user)
    if not api.can_review(user, work):
        raise Http404
    versions = DocumentVersion.objects.filter(work=work).order_by("-number")
    number = request.GET.get("version")
    if number is None:
        version = versions.first()
    else:
        try:
            version = get_object_or_404(versions, number=int(number))
        except (ValueError, OverflowError):
            raise Http404 from None

    blocked = ""
    size = 0
    standard = "general"
    if not version:
        blocked = "此作品还没有可审查的版本。"
    else:
        task = getattr(version, "review_task", None)
        spec = (task and task.profile) or profile(version.segments)
        standard = spec["key"] if spec["key"] in NAMES else "general"
        size = len(deepseek.serialize(version.segments).encode())
        if size > deepseek.MAX_INPUT_BYTES:
            blocked = "超过单次 120,000 字节上限，未发送。请继续使用本地审查。"
        elif not any(s["text"].strip() for s in version.segments):
            blocked = "没有可审查的正文。"
        elif (
            os.getenv("DEEPSEEK_REVIEW_ENABLED") != "1"
            or not os.getenv("DEEPSEEK_API_KEY", "").strip()
        ):
            blocked = "未启用 DeepSeek 或未配置密钥。本地规则审查仍可使用。"

    if request.method == "POST":
        if blocked:
            return HttpResponseBadRequest(blocked)
        token = request.POST.get("confirmation")
        expected = request.session.get("ai_confirmation")
        if (
            not token
            or expected != [user.pk, version.pk, standard, token]
            or request.POST.get("consent") != "yes"
        ):
            return HttpResponseBadRequest("请重新打开指定版本并确认发送与计费。")
        del request.session["ai_confirmation"]
        attempt, created = Review.objects.get_or_create(
            confirmation=token,
            defaults={"teacher": user, "version": version, "requested_model": deepseek.MODEL},
        )
        if created:
            try:
                attempt.returned_model, attempt.issues = deepseek.review(
                    version.segments, os.environ["DEEPSEEK_API_KEY"].strip(), standard
                )
            except deepseek.ReviewError as exc:
                attempt.error = str(exc)
            attempt.save(update_fields=["returned_model", "issues", "error"])
        return redirect(f"{request.path}?version={version.number}")

    confirmation = None
    if not blocked:
        confirmation = str(uuid.uuid4())
        request.session["ai_confirmation"] = [user.pk, version.pk, standard, confirmation]
    return render(
        request,
        "ai_review/work.html",
        {
            "work": work,
            "versions": versions.values_list("number", flat=True),
            "version": version,
            "model": deepseek.MODEL,
            "input_size": f"{size:,}",
            "standard_name": NAMES[standard],
            "blocked": blocked,
            "confirmation": confirmation,
            "attempts": Review.objects.filter(version=version).order_by("-pk"),
        },
    )
