from django.conf import settings
from django.db import models
from django.db.models.functions import Greatest, Least


class Conversation(models.Model):
    # 个人私信不关联物品，owner 记录首条消息的接收人。
    item = models.ForeignKey("catalog.Item", on_delete=models.PROTECT, related_name="+", null=True)
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    initiator = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+"
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "私信会话"
        verbose_name_plural = "私信会话"
        constraints = [
            models.UniqueConstraint(
                fields=["item", "owner", "initiator"], name="messaging_unique_conversation"
            ),
            models.UniqueConstraint(
                Least("owner", "initiator"),
                Greatest("owner", "initiator"),
                condition=models.Q(item__isnull=True),
                name="messaging_unique_personal_pair",
            ),
            models.CheckConstraint(
                condition=~models.Q(owner=models.F("initiator")),
                name="messaging_distinct_participants",
            ),
        ]


class Message(models.Model):
    conversation = models.ForeignKey(
        Conversation, on_delete=models.PROTECT, related_name="messages"
    )
    sender = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    recipient = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+"
    )
    body = models.CharField(max_length=500)
    created_at = models.DateTimeField(auto_now_add=True)
    read_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        verbose_name = "私信消息"
        verbose_name_plural = "私信消息"
        ordering = ["id"]
        constraints = [
            models.CheckConstraint(
                condition=~models.Q(sender=models.F("recipient")),
                name="messaging_distinct_sender_recipient",
            ),
        ]


class ConversationAccess(models.Model):
    conversation = models.ForeignKey(Conversation, on_delete=models.PROTECT, related_name="+")
    reviewer = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+"
    )
    viewed_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "私信查阅记录"
        verbose_name_plural = "私信查阅记录"
