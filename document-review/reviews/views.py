"""审查与复核页面（B 包，路径 /reviews/）。

权限来自 C 的公共检查（test_console.api）：读取按本组学生或负责教师，
决定与解决仅限负责教师；写操作全部 POST + CSRF，服务端按目标记录回查归属。
代操作审计在读写入口记录（action=retry/decide/resolve，outcome=success/denied/invalid/failed）。
提示信息用 session 一次性存放（工程未启用 django.contrib.messages，B 不改公共配置）。
"""

from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.db import transaction
from django.http import HttpResponseForbidden, HttpResponseNotFound
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST, require_safe

from classroom.models import User
from submissions.models import DocumentVersion
from test_console import api

from .models import Decision, ReviewTask
from .services import decide_issue, resolve_issue, retry_review

_NOTICE_KEY = "review_notice"


def _set_notice(request, level, text):
    request.session[_NOTICE_KEY] = {"level": level, "text": text}


def _pop_notice(request):
    notice = request.session.pop(_NOTICE_KEY, None)
    return notice or {}


def _read_denied(request, version, action):
    _audit(request, action, "version", version.pk, "denied")
    if request.user.role not in (User.Role.STUDENT, User.Role.TEACHER):
        return HttpResponseForbidden()
    return HttpResponseNotFound()


def _audit(request, action, object_type, object_id, outcome):
    api.audit(request, action=action, object_type=object_type, object_id=object_id, outcome=outcome)


@login_required
@require_safe
def detail(request, version_id):
    version = get_object_or_404(DocumentVersion, id=version_id)
    work = version.work
    if not api.can_read(request.user, work):
        return _read_denied(request, version, "results")
    _audit(request, "results", "version", version_id, "success")
    task = ReviewTask.objects.filter(version=version).first()
    status = task.status if task is not None else ReviewTask.Status.PENDING
    issues = (
        list(
            task.issues.select_related(
                "resolved__revision", "resolved__resolved_by"
            ).prefetch_related("decisions__decided_by")
        )
        if task
        else []
    )
    higher_versions = DocumentVersion.objects.filter(work=work, number__gt=version.number).order_by(
        "number"
    )
    return render(
        request,
        "reviews/detail.html",
        {
            "version": version,
            "work": work,
            "task": task,
            "status": status,
            "status_label": ReviewTask.Status(status).label,
            "issues": issues,
            "runs": list(task.runs.all()) if task else [],
            "can_review": api.can_review(request.user, work),
            "higher_versions": higher_versions,
            "decision_choices": Decision.Choice.choices,
            "notice": _pop_notice(request),
        },
    )


@login_required
@require_POST
@transaction.atomic
def retry(request, version_id):
    version = get_object_or_404(DocumentVersion, id=version_id)
    if not api.can_read(request.user, version.work):
        return _read_denied(request, version, "retry")
    try:
        task = retry_review(user=request.user, version_id=version_id)
    except ValidationError as exc:
        _audit(request, "retry", "version", version_id, "invalid")
        _set_notice(request, "error", "。".join(exc.messages))
    except Exception:
        _audit(request, "retry", "version", version_id, "failed")
        _set_notice(request, "error", "重试执行失败，已保留失败记录。")
    else:
        if task.status == ReviewTask.Status.COMPLETED:
            _audit(request, "retry", "version", version_id, "success")
            _set_notice(request, "success", "已重新执行审查。")
        else:
            _audit(request, "retry", "version", version_id, "failed")
            _set_notice(request, "error", "重试执行失败，已保留失败记录。")
    return redirect("reviews:detail", version_id=version_id)


@login_required
@require_POST
@transaction.atomic
def decide(request, issue_id):
    from .models import Issue

    issue = get_object_or_404(Issue, id=issue_id)
    work = issue.task.version.work
    if not api.can_review(request.user, work):
        _audit(request, "decide", "issue", issue_id, "denied")
        return (
            HttpResponseForbidden()
            if request.user.role != User.Role.TEACHER or api.can_read(request.user, work)
            else HttpResponseNotFound()
        )
    try:
        decide_issue(
            user=request.user,
            issue_id=issue_id,
            decision=request.POST.get("decision", ""),
            reason=request.POST.get("reason", ""),
        )
    except ValidationError as exc:
        _audit(request, "decide", "issue", issue_id, "invalid")
        _set_notice(request, "error", "。".join(exc.messages))
    else:
        _audit(request, "decide", "issue", issue_id, "success")
        _set_notice(request, "success", "已保存复核决定。")
    return redirect("reviews:detail", version_id=issue.task.version_id)


@login_required
@require_POST
@transaction.atomic
def resolve(request, issue_id):
    from .models import Issue

    issue = get_object_or_404(Issue, id=issue_id)
    work = issue.task.version.work
    if not api.can_review(request.user, work):
        _audit(request, "resolve", "issue", issue_id, "denied")
        return (
            HttpResponseForbidden()
            if request.user.role != User.Role.TEACHER or api.can_read(request.user, work)
            else HttpResponseNotFound()
        )
    try:
        resolve_issue(
            user=request.user,
            issue_id=issue_id,
            revision_id=request.POST.get("revision_id", ""),
            reason=request.POST.get("reason", ""),
        )
    except ValidationError as exc:
        _audit(request, "resolve", "issue", issue_id, "invalid")
        _set_notice(request, "error", "。".join(exc.messages))
    else:
        _audit(request, "resolve", "issue", issue_id, "success")
        _set_notice(request, "success", "已记录解决结果。")
    return redirect("reviews:detail", version_id=issue.task.version_id)
