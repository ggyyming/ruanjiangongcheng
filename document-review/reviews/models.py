"""审查与复核数据模型（B 包）。

- ReviewTask：每个文档版本一个审查任务，记录模板基线与执行状态。
  失败后本组学生或负责教师可重试，历史失败记录保留（ReviewRun）。
- Issue：一次成功执行发布的候选，含类别、依据片段（位置+文本）与解释。
- Decision：教师逐条决定，只追加不覆盖，最新一条为准。
- Resolution：已确认问题对照同一作品更高版本确认解决；已解决不可改判。
"""

from django.conf import settings
from django.db import models


class Standard(models.Model):
    """每次发布都是一个新版本。空班级代表公共标准。"""

    course = models.ForeignKey("classroom.TeachingClass", on_delete=models.PROTECT, null=True)
    author = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    name = models.CharField(max_length=60)
    sections = models.JSONField()
    active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)


class ClassTemplate(models.Model):
    """未配置时只执行离线通用检查。"""

    course = models.OneToOneField("classroom.TeachingClass", on_delete=models.CASCADE)
    standard = models.ForeignKey(Standard, on_delete=models.CASCADE)


class ReviewTask(models.Model):
    class Status(models.TextChoices):
        PENDING = "pending", "待执行"
        RUNNING = "running", "执行中"
        COMPLETED = "completed", "已完成"
        FAILED = "failed", "失败"

    version = models.OneToOneField(
        "submissions.DocumentVersion",
        on_delete=models.PROTECT,
        related_name="review_task",
        verbose_name="文档版本",
    )
    status = models.CharField(
        max_length=10, choices=Status.choices, default=Status.PENDING, verbose_name="执行状态"
    )
    profile = models.JSONField(default=dict, blank=True)
    template_id = models.CharField("模板编号", max_length=50, default="TPL-COURSE-01")
    template_version = models.CharField("模板版本", max_length=20, default="v0.1")
    started_at = models.DateTimeField("开始时间", null=True, blank=True)
    finished_at = models.DateTimeField("结束时间", null=True, blank=True)
    error_message = models.CharField("失败信息", max_length=500, blank=True)

    class Meta:
        verbose_name = "审查任务"
        verbose_name_plural = "审查任务"


class ReviewRun(models.Model):
    """历次执行记录：重试不创建文档版本，同一版本保留全部失败历史。"""

    class Status(models.TextChoices):
        COMPLETED = "completed", "已完成"
        FAILED = "failed", "失败"

    profile = models.JSONField(default=dict, blank=True)
    task = models.ForeignKey(ReviewTask, on_delete=models.CASCADE, related_name="runs")
    status = models.CharField(max_length=10, choices=Status.choices, verbose_name="结果")
    started_at = models.DateTimeField("开始时间", auto_now_add=True)
    finished_at = models.DateTimeField("结束时间", null=True, blank=True)
    error_message = models.CharField("失败信息", max_length=500, blank=True)

    class Meta:
        verbose_name = "审查执行记录"
        verbose_name_plural = "审查执行记录"
        ordering = ["id"]


class Issue(models.Model):
    class Category(models.TextChoices):
        TYPO = "typo", "疑似错别字"
        CONTENT = "content", "内容缺失"
        CONFLICT = "conflict", "逻辑冲突"
        TRACE = "trace", "证据核对"
        TEMPLATE = "template", "章节缺项"
        VAGUE = "vague", "模糊表述"
        ACCEPTANCE = "acceptance", "验收条件缺失"
        TERM = "term", "术语不一致"
        MANUAL = "manual", "人工核对"

    task = models.ForeignKey(ReviewTask, on_delete=models.CASCADE, related_name="issues")
    archived_in = models.ForeignKey(
        ReviewRun, null=True, related_name="previous_issues", on_delete=models.PROTECT
    )
    suggestion = models.CharField(max_length=500, blank=True)
    priority = models.CharField(
        max_length=8,
        choices=[("high", "优先修改"), ("normal", "建议修改"), ("check", "待核实")],
        default="normal",
    )
    category = models.CharField(max_length=12, choices=Category.choices, verbose_name="类别")
    title = models.CharField("标题", max_length=160)
    explanation = models.CharField("解释", max_length=500, blank=True)
    template_ref = models.CharField("模板编号引用", max_length=50, blank=True)
    evidence = models.JSONField("依据片段", default=list, blank=True)

    class Meta:
        verbose_name = "审查候选"
        verbose_name_plural = "审查候选"
        ordering = ["id"]

    @property
    def latest_decision(self):
        return self.decisions.first()

    @property
    def resolution(self):
        try:
            return self.resolved
        except Issue.resolved.RelatedObjectDoesNotExist:
            return None


class Decision(models.Model):
    class Choice(models.TextChoices):
        CONFIRM = "confirm", "确认"
        REJECT = "reject", "驳回"
        UNVERIFIED = "unverified", "待核实"

    issue = models.ForeignKey(Issue, on_delete=models.CASCADE, related_name="decisions")
    decision = models.CharField(max_length=12, choices=Choice.choices, verbose_name="决定")
    reason = models.CharField("理由", max_length=500)
    decided_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="review_decisions"
    )
    decided_at = models.DateTimeField("决定时间", auto_now_add=True)

    class Meta:
        verbose_name = "教师决定"
        verbose_name_plural = "教师决定"
        ordering = ["-id"]


class Resolution(models.Model):
    issue = models.OneToOneField(Issue, on_delete=models.CASCADE, related_name="resolved")
    revision = models.ForeignKey(
        "submissions.DocumentVersion",
        on_delete=models.PROTECT,
        related_name="resolved_issues",
        verbose_name="核对版本",
    )
    reason = models.CharField("解决依据", max_length=500)
    resolved_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="review_resolutions"
    )
    resolved_at = models.DateTimeField("解决时间", auto_now_add=True)

    class Meta:
        verbose_name = "解决记录"
        verbose_name_plural = "解决记录"
