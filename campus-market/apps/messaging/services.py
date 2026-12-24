"""私信发送服务（A1）。

发送规则（任务 A1）：
- 首次联系传 ``item_id``，回复传 ``conversation_id``，必须且只能传其一。
- 只允许已通过校内身份审核的有效用户发送；既有会话在物品下架后仍可回复。
- 首发从 ``Item.owner`` 取得物主，禁止自发、未公开物品；回复从会话推导另一方。
- 正文先 ``strip()``，长度 1～500，再经 C0 的敏感词检查，通过后才写入。
"""

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.http import Http404

from apps.accounts.services import is_verified
from apps.catalog.models import Item
from apps.catalog.services import can_display
from apps.messaging.models import Conversation, Message

MAX_BODY_LENGTH = 500


def _validate_body(body: str) -> None:
    """调用 C0 的敏感词检查（``apps.messaging.moderation.validate_message_body``）。

    C0 未接入时拒绝发送，绝不静默放行。
    """
    try:
        from apps.messaging.moderation import validate_message_body
    except ImportError:
        raise ValidationError("消息审查服务未就绪，暂时无法发送。", code="moderation_unavailable")
    validate_message_body(body=body)


@transaction.atomic
def send_message(*, actor, body: str, item_id=None, conversation_id=None) -> Message:
    """发送一条私信。

    首次联系传 ``item_id``，回复传 ``conversation_id``，二者必须且只能传一个。
    成功返回已保存的 :class:`Message`。
    """
    if (item_id is None) == (conversation_id is None):
        raise ValidationError("请指定联系物品或会话。", code="invalid_target")

    if not (actor.is_authenticated and is_verified(user_id=actor.id)):
        raise PermissionDenied("仅已通过校内身份审核的用户可发送私信。")

    body = (body or "").strip()
    if not body:
        raise ValidationError("消息不能为空。", code="invalid_body")
    if len(body) > MAX_BODY_LENGTH:
        raise ValidationError("消息不能超过 500 字。", code="invalid_body")

    _validate_body(body)

    if item_id is not None:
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
        conversation = Conversation.objects.select_related("owner", "initiator").filter(
            pk=conversation_id
        ).first()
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
