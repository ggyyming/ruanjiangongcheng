import logging

from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.http import FileResponse, Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_http_methods, require_safe

from classroom.models import StudyGroup, User, Work
from reviews import services as review_services
from reviews.profiles import choices
from test_console import api as console_api

from .models import DocumentVersion
from .parsing import MAX_FILE_SIZE, InvalidSubmission
from .services import SubmissionNotAllowed, submit_version

logger = logging.getLogger(__name__)

_REVIEW_LABELS = {
    "pending": "待执行",
    "running": "执行中",
    "completed": "已完成",
    "failed": "执行失败",
}


def _audit(request, action, object_type, object_id, outcome):
    console_api.audit(
        request, action=action, object_type=object_type, object_id=object_id, outcome=outcome
    )


def _valid_role(user):
    return user.role in {User.Role.TEACHER, User.Role.STUDENT}


def _review_state(version_id):
    try:
        status = review_services.review_status(version_id)
    except Exception:
        logger.warning("读取版本 %s 的审查状态失败。", version_id)
        return {"value": "unavailable", "label": "审查状态暂不可用"}
    return {"value": status, "label": _REVIEW_LABELS.get(status, "未知审查状态")}


def _work_for(group):
    return Work.objects.filter(group_id=group.pk).first()


def _upload_context(group, error=None):
    return {
        "group": group,
        "work": _work_for(group),
        "error": error,
        "standards": choices(group.teaching_class),
    }


@login_required
@require_http_methods(["GET", "POST"])
def upload(request, group_id):
    if request.user.role != User.Role.STUDENT:
        _audit(request, "upload", "group", group_id, "denied")
        raise PermissionDenied
    group = get_object_or_404(StudyGroup.objects.select_related("teaching_class"), pk=group_id)
    if not console_api.can_submit(request.user, group):
        _audit(request, "upload", "group", group_id, "denied")
        raise Http404
    if request.method == "GET":
        return render(request, "submissions/upload.html", _upload_context(group))

    files = request.FILES.getlist("file")
    if len(request.FILES) != 1 or len(files) != 1 or not files[0].name:
        _audit(request, "upload", "group", group_id, "invalid")
        return render(
            request,
            "submissions/upload.html",
            _upload_context(group, "每次请选择一个文件。"),
        )
    uploaded = files[0]
    if uploaded.size is not None and uploaded.size > MAX_FILE_SIZE:
        _audit(request, "upload", "group", group_id, "invalid")
        return render(
            request,
            "submissions/upload.html",
            _upload_context(group, "文件不能超过 20 MiB（20,971,520 字节，含上限）。"),
        )
    try:
        data = uploaded.read(MAX_FILE_SIZE + 1)
        version = submit_version(request.user, group, uploaded.name, data, request=request)
    except console_api.AuditUnavailable:
        raise
    except SubmissionNotAllowed:
        _audit(request, "upload", "group", group_id, "denied")
        raise Http404 from None
    except InvalidSubmission as exc:
        _audit(request, "upload", "group", group_id, "invalid")
        return render(request, "submissions/upload.html", _upload_context(group, str(exc)))
    except Exception:
        _audit(request, "upload", "group", group_id, "failed")
        raise
    return redirect("submissions:detail", version_id=version.pk)


@login_required
@require_safe
def history(request, work_id):
    if not _valid_role(request.user):
        _audit(request, "history", "work", work_id, "denied")
        raise PermissionDenied
    work = get_object_or_404(Work.objects.select_related("group__teaching_class"), pk=work_id)
    if not console_api.can_read(request.user, work):
        _audit(request, "history", "work", work_id, "denied")
        raise Http404
    versions = work.versions.select_related("submitted_by").order_by("-number")
    rows = [{"version": version, "review": _review_state(version.pk)} for version in versions]
    can_upload = request.user.role == User.Role.STUDENT and console_api.can_submit(
        request.user, work.group
    )
    _audit(request, "history", "work", work_id, "success")
    return render(
        request,
        "submissions/history.html",
        {"work": work, "rows": rows, "can_upload": can_upload},
    )


@login_required
@require_safe
def detail(request, version_id):
    if not _valid_role(request.user):
        _audit(request, "read", "version", version_id, "denied")
        raise PermissionDenied
    version = get_object_or_404(
        DocumentVersion.objects.select_related("work__group__teaching_class", "submitted_by"),
        pk=version_id,
    )
    if not console_api.can_read(request.user, version.work):
        _audit(request, "read", "version", version_id, "denied")
        raise Http404
    can_upload = request.user.role == User.Role.STUDENT and console_api.can_submit(
        request.user, version.work.group
    )
    if version.file_format in {DocumentVersion.Format.MARKDOWN, DocumentVersion.Format.TEXT}:
        previous = 0
        for segment in version.segments:
            # 仅在展示时标记空行，保留审查证据引用的片段序号。
            line = int(segment["location"].split()[1])
            segment["blank_before"] = line - previous - 1
            previous = line
    _audit(request, "read", "version", version_id, "success")
    return render(
        request,
        "submissions/detail.html",
        {
            "version": version,
            "review": _review_state(version.pk),
            "can_upload": can_upload,
        },
    )


@login_required
@require_safe
def download(request, version_id):
    if not _valid_role(request.user):
        _audit(request, "download", "version", version_id, "denied")
        raise PermissionDenied
    version = get_object_or_404(
        DocumentVersion.objects.select_related("work__group__teaching_class"), pk=version_id
    )
    if not console_api.can_read(request.user, version.work):
        _audit(request, "download", "version", version_id, "denied")
        raise Http404
    if not version.original.name:
        _audit(request, "download", "version", version_id, "failed")
        raise Http404("原件不存在。")
    try:
        original = version.original.open("rb")
    except (FileNotFoundError, OSError, ValueError):
        _audit(request, "download", "version", version_id, "failed")
        raise Http404("原件不存在。") from None
    _audit(request, "download", "version", version_id, "success")
    return FileResponse(
        original,
        as_attachment=True,
        filename=version.original_name,
        content_type="application/octet-stream",
    )
