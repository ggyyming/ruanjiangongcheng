from django.conf import settings
from django.db import models


class AuditLog(models.Model):
    """工程测试控制台的审计记录。

    保存真实操作者、目标身份、动作、对象、时间与结果；代操作退出后仍可追溯。
    日志不保存口令、会话凭据、邀请码或文档正文。
    """

    class Outcome(models.TextChoices):
        SUCCESS = "success", "成功"
        DENIED = "denied", "拒绝"
        INVALID = "invalid", "无效"
        FAILED = "failed", "失败"

    real_user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+"
    )
    target_user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="+",
    )
    action = models.CharField("动作", max_length=20)
    object_type = models.CharField("对象类型", max_length=20)
    object_id = models.PositiveBigIntegerField("对象主键")
    outcome = models.CharField("结果", max_length=10, choices=Outcome.choices)
    created_at = models.DateTimeField("时间", auto_now_add=True)

    class Meta:
        verbose_name = "控制台审计记录"
        verbose_name_plural = "控制台审计记录"
        ordering = ["id"]
