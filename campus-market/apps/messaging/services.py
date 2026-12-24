"""私信发送服务（A1）。

发送规则（任务 A1）：
- 按物品、个人用户名或已有会话发送，必须且只能指定一个目标。
- 有效管理员和已通过校内认证的普通用户可发送；物品下架后仍可回复。
- 首发从 ``Item.owner`` 取得物主，禁止自发、未公开物品；回复从会话推导另一方。
- 正文先 ``strip()``，长度 1～500，再经 C0 的敏感词检查，通过后才写入。
"""

from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.db.models import Q
from django.http import Http404

from apps.accounts.services import is_verified
from apps.catalog.models import Item
from apps.catalog.services import can_display
from apps.messaging.models import Conversation, Message
from apps.messaging.moderation import validate_message_body

MAX_BODY_LENGTH = 500


def can_send(actor):
    return (
        actor.is_authenticated
        and actor.is_active
        and (actor.is_staff or is_verified(user_id=actor.id))
    )


@transaction.atomic
def send_message(*, actor, body: str, item_id=None, conversation_id=None, username=None) -> Message:
    """发送物品咨询、个人私信或回复。"""
    if sum(v is not None for v in (item_id, conversation_id, username)) != 1:
        raise ValidationError("请指定一个物品、用户或会话。", code="invalid_target")

    if not can_send(actor):
        raise PermissionDenied("仅管理员或已通过校内身份审核的用户可发送私信。")

    body = (body or "").strip()
    if not body:
        raise ValidationError("消息不能为空。", code="invalid_body")
    if len(body) > MAX_BODY_LENGTH:
        raise ValidationError("消息不能超过 500 字。", code="invalid_body")

    validate_message_body(body=body)

    if username is not None:
        recipient = get_user_model().objects.filter(username=username, is_active=True).first()
        if recipient is None:
            raise ValidationError("找不到该用户，请核对用户名。", code="invalid_recipient")
        if recipient == actor:
            raise ValidationError("不能给自己发私信。", code="invalid_recipient")
        conversation, _ = Conversation.objects.filter(
            Q(owner=recipient, initiator=actor) | Q(owner=actor, initiator=recipient)
        ).get_or_create(item=None, defaults={"owner": recipient, "initiator": actor})
    elif item_id is not None:
        item = Item.objects.select_related("owner").filter(pk=item_id).first()
        if item is None:
            raise Http404("物品不存在。")
        if item.owner_id == actor.id:
            raise PermissionDenied("不能联系自己发布的物品。")
        if not can_display(item_id=item.id):
            raise PermissionDenied("该物品当前不可发起咨询。")
        recipient = item.owner
        conversation, _ = Conversation.objects.get_or_create(
            item=item, owner=item.owner, initiator=actor
        )
    else:
        conversation = (
            Conversation.objects.select_related("owner", "initiator")
            .filter(pk=conversation_id)
            .first()
        )
        if conversation is None:
            raise Http404("会话不存在。")
        if actor.id not in (conversation.owner_id, conversation.initiator_id):
            raise Http404("会话不存在。")
        recipient = (
            conversation.owner if actor.id == conversation.initiator_id else conversation.initiator
        )

    return Message.objects.create(
        conversation=conversation, sender=actor, recipient=recipient, body=body
    )
