"""审查与复核页面（B 包，路径 /reviews/）。

权限来自 C 的公共检查（test_console.api）：读取按本组学生或负责教师，
决定与解决仅限负责教师；写操作全部 POST + CSRF，服务端按目标记录回查归属。
代操作审计在读写入口记录（action=retry/decide/resolve，outcome=success/denied/invalid/failed）。
提示信息用 session 一次性存放（工程未启用 django.contrib.messages，B 不改公共配置）。
"""

from difflib import unified_diff

from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.db import transaction
from django.http import HttpResponse, HttpResponseForbidden, HttpResponseNotFound
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST, require_safe

from classroom.models import User
from submissions.models import DocumentVersion
from test_console import api

from . import profiles, services
from .models import Decision, ReviewTask
from .reading import reading_view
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
            task.issues.filter(archived_in=None)
            .select_related("resolved__revision", "resolved__resolved_by")
            .prefetch_related("decisions__decided_by")
        )
        if task
        else []
    )
    if request.GET.get("export") == "txt" and status == ReviewTask.Status.COMPLETED:
        return _export(version, task, issues)
    can_review = api.can_review(request.user, work)
    can_change = (
        can_review
        and not request.is_impersonating
        and status == ReviewTask.Status.COMPLETED
        and not any(i.latest_decision for i in issues)
    )
    previous = (
        DocumentVersion.objects.filter(work=work, number__lt=version.number)
        .order_by("-number")
        .first()
        if version.number > 1
        else None
    )
    changes = []
    diff_limited = False
    if previous:
        if max(len(previous.segments), len(version.segments)) <= 3000:
            changes = list(
                unified_diff(
                    [s["text"] for s in previous.segments],
                    [s["text"] for s in version.segments],
                    fromfile=f"版本 {previous.number}",
                    tofile=f"版本 {version.number}",
                    n=1,
                    lineterm="",
                )
            )
        else:
            diff_limited = True
    rows, outline = reading_view(version.segments, task.profile.get("sections", []) if task else [])
    higher_versions = DocumentVersion.objects.filter(work=work, number__gt=version.number).order_by(
        "number"
    )
    return render(
        request,
        "reviews/detail.html",
        {
            "version": version,
            "work": work,
            "rows": rows,
            "outline": outline,
            "task": task,
            "status": status,
            "status_label": ReviewTask.Status(status).label,
            "issues": issues,
            "runs": list(task.runs.prefetch_related("previous_issues")) if task else [],
            "previous": previous,
            "changes": changes,
            "diff_limited": diff_limited,
            "standards": profiles.choices(work.group.teaching_class) if can_change else [],
            "mismatch": any(i.title == "未匹配到模板章节" for i in issues),
            "legacy": task and task.template_version != services.TEMPLATE_VERSION,
            "high": sum(i.priority == "high" for i in issues),
            "categories": dict((i.category, i.get_category_display()) for i in issues),
            "can_review": can_review,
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


def _export(version, task, issues):
    lines = [
        f"{version.original_name} · 版本 {version.number}",
        f"本地审查 · {task.profile.get('name', task.template_id)} · {task.template_version}",
        f"共 {len(issues)} 组候选，需人工复核。",
    ]
    if version.no_text_pages:
        lines.append(
            "无可提取文字的页码　" + "、".join(map(str, version.no_text_pages)) + "。未审图片。"
        )
    for n, i in enumerate(issues, 1):
        lines.extend(["", f"{n}. [{i.get_priority_display()}] {i.title}", i.explanation])
        if i.suggestion:
            lines.append(f"建议　{i.suggestion}")
        lines.extend(f"{s['location']}　{s['text']}" for s in i.evidence)
        if i.latest_decision:
            lines.append(
                f"最新决定　{i.latest_decision.get_decision_display()}　{i.latest_decision.reason}"
            )
        if i.resolution:
            lines.append(f"已确认解决　版本 {i.resolution.revision.number}　{i.resolution.reason}")
    response = HttpResponse("\ufeff" + "\r\n".join(lines), content_type="text/plain; charset=utf-8")
    response["Content-Disposition"] = f'attachment; filename="review-{version.pk}.txt"'
    return response


@login_required
@require_POST
@transaction.atomic
def change_standard(request, version_id):
    version = get_object_or_404(DocumentVersion, id=version_id, review_task__isnull=False)
    if request.is_impersonating or not api.can_review(request.user, version.work):
        _audit(request, "standard", "version", version.pk, "denied")
        return HttpResponseForbidden()
    try:
        services.change_standard(request.user, version, request.POST.get("standard", ""))
    except ValidationError as exc:
        _audit(request, "standard", "version", version.pk, "invalid")
        _set_notice(request, "error", exc.messages[0])
    else:
        _audit(request, "standard", "version", version.pk, "success")
        _set_notice(request, "success", "本地审查已更新，可在执行记录中查看上次结果。")
    return redirect("reviews:detail", version_id=version.pk)
