"""审查与复核服务（B 包）。

对外接口（统一接口 05）：
- start_review(version_id) -> None：A 在版本保存成功后调用一次。
- review_status(version_id) -> str：pending/running/completed/failed。
- review_summary(work_id) -> dict：最新版状态、待复核数、待核实数与历史未结。

执行与重试：
- 首版在本机同步执行；规则失败也落库，不回滚版本，不发布部分候选。
- 只有失败后本组学生或负责教师能重试；不重复运行执行中或已成功的任务；
  同一版本保留历次失败记录，重试不创建文档版本。

教师决定与解决：
- 逐条确认、驳回或待核实，理由必填，历史只追加，最新决定为准。
- 已确认问题由负责教师对照同一作品的更高版本确认解决；已解决不可改判。
"""

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.db.models import Count, OuterRef, Q, Subquery
from django.utils import timezone

from submissions.models import DocumentVersion

from .models import Decision, Issue, Resolution, ReviewRun, ReviewTask
from .profiles import profile
from .rules import run_rules

TEMPLATE_ID = "TPL-COURSE-01"
TEMPLATE_VERSION = "v2.0"


def _get_version(version_id):
    if not str(version_id).isdecimal() or len(str(version_id)) > 19 or int(version_id) > 2**63 - 1:
        raise ValidationError("请选择有效的文档版本")
    version = DocumentVersion.objects.filter(id=version_id).first()
    if version is None:
        raise ValidationError("文档版本不存在")
    return version


def _run_once(task):
    """执行一轮审查：运行本地规则，成功发布候选，失败记录历史。"""
    if not task.profile:
        task.profile = profile(task.version.segments)
        task.template_id = _template_id(task.profile)
        task.template_version = TEMPLATE_VERSION
        task.save(update_fields=["template_id", "template_version", "profile"])
    task.status = ReviewTask.Status.RUNNING
    task.started_at = timezone.now()
    task.error_message = ""
    task.save(update_fields=["status", "started_at", "error_message"])
    run = ReviewRun.objects.create(
        task=task, profile=task.profile, status=ReviewRun.Status.COMPLETED
    )
    try:
        with transaction.atomic():
            issues = run_rules(task.version.segments, task.profile)
            Issue.objects.bulk_create([Issue(task=task, **data) for data in issues])
    except Exception as exc:  # 规则或发布失败：保留失败记录，不发布部分候选
        run.status = ReviewRun.Status.FAILED
        run.error_message = str(exc)[:500]
        run.finished_at = timezone.now()
        run.save(update_fields=["status", "error_message", "finished_at"])
        task.status = ReviewTask.Status.FAILED
        task.error_message = str(exc)[:500]
        task.finished_at = timezone.now()
        task.save(update_fields=["status", "error_message", "finished_at"])
        return task
    run.finished_at = timezone.now()
    run.save(update_fields=["finished_at"])
    task.status = ReviewTask.Status.COMPLETED
    task.finished_at = timezone.now()
    task.save(update_fields=["status", "finished_at"])
    return task


def _template_id(spec):
    return TEMPLATE_ID if spec["key"] == "srs" else spec["key"]


def queue_review(version, spec):
    return ReviewTask.objects.create(
        version=version,
        profile=spec,
        template_id=_template_id(spec),
        template_version=TEMPLATE_VERSION,
    )


@transaction.atomic
def change_standard(user, version, choice):
    from test_console import api

    if not api.can_review(user, version.work):
        raise PermissionDenied
    task = ReviewTask.objects.select_for_update().get(version=version)
    if task.status != ReviewTask.Status.COMPLETED:
        raise ValidationError("只能切换已完成审查的标准。")
    active = task.issues.select_for_update().filter(archived_in=None)
    if Decision.objects.filter(issue__in=active).exists():
        raise ValidationError("已有复核决定，请提交新版后选择标准。")
    spec = profile(version.segments, choice, version.work.group.teaching_class)
    if task.template_version == TEMPLATE_VERSION and task.profile.get("key") == spec["key"]:
        raise ValidationError("当前已采用该标准，无需重复审查。")
    prior = task.runs.filter(status=ReviewRun.Status.COMPLETED).last()
    if not prior:
        raise ValidationError("未找到原执行记录，保留当前结果。")
    active.update(archived_in=prior)
    task.profile = spec
    task.template_id = _template_id(spec)
    task.template_version = TEMPLATE_VERSION
    task.save(update_fields=["profile", "template_id", "template_version"])
    if _run_once(task).status != ReviewTask.Status.COMPLETED:
        raise ValidationError("切换标准失败，已保留原结果。")


@transaction.atomic
def start_review(version_id):
    """A 在版本保存成功后调用：幂等，完成不重跑，执行中不重复。"""
    version = _get_version(version_id)
    task = ReviewTask.objects.select_for_update().filter(version=version).first()
    if task is None:
        task = queue_review(version, profile(version.segments))
    elif task.status != ReviewTask.Status.PENDING:
        return None
    _run_once(task)
    return None


@transaction.atomic
def record_start_failure(version_id):
    """启动事务已回滚时独立登记失败，不覆盖已运行的任务。"""
    task, _ = ReviewTask.objects.select_for_update().get_or_create(
        version_id=version_id,
        defaults={
            "template_id": TEMPLATE_ID,
            "template_version": TEMPLATE_VERSION,
            "status": ReviewTask.Status.PENDING,
        },
    )
    if task.status != ReviewTask.Status.PENDING:
        return
    task.status = ReviewTask.Status.FAILED
    task.finished_at = timezone.now()
    task.error_message = "审查启动失败，请手动重试。"
    task.save(update_fields=["status", "finished_at", "error_message"])
    ReviewRun.objects.create(
        task=task,
        profile=task.profile,
        status=ReviewRun.Status.FAILED,
        error_message=task.error_message,
        finished_at=task.finished_at,
    )


@transaction.atomic
def retry_review(*, user, version_id):
    """失败后本组学生或负责教师手动重试；执行中或已完成的任务不接受重试。"""
    from test_console import api

    version = _get_version(version_id)
    if not api.can_read(user, version.work):
        raise PermissionDenied("无权重试该版本的审查")
    task = ReviewTask.objects.select_for_update().filter(version=version).first()
    if task is None or task.status != ReviewTask.Status.FAILED:
        raise ValidationError("仅失败的审查任务可以重试")
    _run_once(task)
    return task


def review_status(version_id):
    """版本审查状态：尚无任务时为 pending。"""
    task = ReviewTask.objects.filter(version_id=version_id).first()
    return task.status if task is not None else ReviewTask.Status.PENDING


def review_summary(work_id):
    """历史提醒与最新任务是否完成无关。每个作品最多三次查询。"""
    latest = (
        DocumentVersion.objects.filter(work_id=work_id)
        .order_by("-number")
        .values("id", "number", "review_task__status")
        .first()
    )
    summary = {
        "version_id": None,
        "status": None,
        "pending_count": None,
        "unverified_count": None,
        "has_history_open": False,
    }
    if latest is None:
        return summary
    summary["version_id"] = latest["id"]
    summary["status"] = latest["review_task__status"] or ReviewTask.Status.PENDING
    decisions = Decision.objects.filter(issue_id=OuterRef("pk")).order_by("-id")
    issues = Issue.objects.filter(task__version__work_id=work_id, archived_in=None).annotate(
        last_choice=Subquery(decisions.values("decision")[:1])
    )
    if summary["status"] == ReviewTask.Status.COMPLETED:
        summary.update(
            issues.filter(task__version_id=latest["id"]).aggregate(
                pending_count=Count("pk", filter=Q(last_choice__isnull=True)),
                unverified_count=Count("pk", filter=Q(last_choice=Decision.Choice.UNVERIFIED)),
            )
        )
    summary["has_history_open"] = (
        issues.filter(task__version__number__lt=latest["number"], resolved__isnull=True)
        .filter(
            Q(last_choice__isnull=True)
            | Q(last_choice__in=[Decision.Choice.UNVERIFIED, Decision.Choice.CONFIRM])
        )
        .exists()
    )
    return summary


@transaction.atomic
def decide_issue(*, user, issue_id, decision, reason):
    """负责教师逐条决定：确认、驳回或待核实；理由必填；历史只追加。"""
    from test_console import api

    issue = Issue.objects.select_for_update().filter(id=issue_id, archived_in=None).first()
    if issue is None:
        raise ValidationError("候选不存在")
    if decision not in (d[0] for d in Decision.Choice.choices):
        raise ValidationError("决定取值无效")
    if not reason.strip():
        raise ValidationError("决定理由不能为空")
    if len(reason.strip()) > 500:
        raise ValidationError("理由不能超过 500 字")
    if issue.resolution is not None:
        raise ValidationError("已解决的问题不能改判")
    if not api.can_review(user, issue.task.version.work):
        raise PermissionDenied("仅负责教师可以复核")
    return Decision.objects.create(
        issue=issue, decision=decision, reason=reason.strip(), decided_by=user
    )


@transaction.atomic
def resolve_issue(*, user, issue_id, revision_id, reason):
    """已确认问题对照同一作品的更高版本确认解决；已解决不可重复或改判。"""
    from test_console import api

    issue = Issue.objects.select_for_update().filter(id=issue_id, archived_in=None).first()
    if issue is None:
        raise ValidationError("候选不存在")
    if not reason.strip():
        raise ValidationError("解决依据不能为空")
    if len(reason.strip()) > 500:
        raise ValidationError("理由不能超过 500 字")
    if issue.resolution is not None:
        raise ValidationError("该问题已确认解决，不能重复处理")
    latest = issue.latest_decision
    if latest is None or latest.decision != Decision.Choice.CONFIRM:
        raise ValidationError("仅已确认的问题可以确认解决")
    revision = _get_version(revision_id)
    work = issue.task.version.work
    if revision.work_id != work.id:
        raise ValidationError("只能对照同一作品的其他版本确认解决")
    if revision.number <= issue.task.version.number:
        raise ValidationError("只能对照更高版本确认解决")
    if not api.can_review(user, work):
        raise PermissionDenied("仅负责教师可以确认解决")
    return Resolution.objects.create(
        issue=issue, revision=revision, reason=reason.strip(), resolved_by=user
    )
