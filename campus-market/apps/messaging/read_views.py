"""B 包：私信未读统计与已读提交接口（JSON，路径 /messages/）。

- unread/：GET，返回本人收到且未读的消息总数与各会话数量。
  统计对象恒为当前用户（客户端不能指定），只认 recipient=本人、read_at 为空，
  按 conversation_id 分组；总数等于消息数，不是会话数。
- 两个接口带 ?split=1 时另返回 consultations（物品咨询未读数）。
- read/：POST，表单 conversation_id、through_id 均为正整数。
  先验证本人参与该会话，且锚点消息确实属于该会话；用一次条件更新
  （本会话、本人收件、尚未读、id ≤ through_id）写入 timezone.now()，
  重复提交不覆盖首次阅读时间。成功返回更新后的同格式统计。

状态码约定：未登录 401；禁止访问 403；编号格式错误 400；
非本人会话或锚点消息不属于该会话 404；错误方法 405。
"""

from django.db.models import Count
from django.http import JsonResponse
from django.utils import timezone

from .models import Conversation, Message


def _unread_stats(request):
    rows = (
        Message.objects.filter(recipient=request.user, read_at__isnull=True)
        .values("conversation_id", "conversation__item_id")
        .annotate(count=Count("id"))
    )
    by_conversation = {str(row["conversation_id"]): row["count"] for row in rows}
    stats = {"total": sum(by_conversation.values()), "by_conversation": by_conversation}
    if request.GET.get("split") == "1":
        stats["consultations"] = sum(
            row["count"] for row in rows if row["conversation__item_id"] is not None
        )
    return stats


def _positive_int(value):
    try:
        number = int(value)
    except (TypeError, ValueError):
        return None
    return number if number > 0 else None


def _guard(request):
    """返回 None 表示放行，否则返回错误响应。"""
    if not request.user.is_authenticated:
        return JsonResponse({"error": "未登录"}, status=401)
    return None


def unread(request):
    error = _guard(request)
    if error is not None:
        return error
    if request.method != "GET":
        return JsonResponse({"error": "方法不允许"}, status=405)
    return JsonResponse(_unread_stats(request))


def read(request):
    error = _guard(request)
    if error is not None:
        return error
    if request.method != "POST":
        return JsonResponse({"error": "方法不允许"}, status=405)
    conversation_id = _positive_int(request.POST.get("conversation_id"))
    through_id = _positive_int(request.POST.get("through_id"))
    if conversation_id is None or through_id is None:
        return JsonResponse({"error": "编号格式错误"}, status=400)
    conversation = Conversation.objects.filter(pk=conversation_id).first()
    if conversation is None or request.user.id not in (
        conversation.owner_id,
        conversation.initiator_id,
    ):
        return JsonResponse({"error": "会话不存在或无权访问"}, status=404)
    if not Message.objects.filter(pk=through_id, conversation_id=conversation_id).exists():
        return JsonResponse({"error": "锚点消息不属于该会话"}, status=404)
    Message.objects.filter(
        conversation_id=conversation_id,
        recipient=request.user,
        read_at__isnull=True,
        id__lte=through_id,
    ).update(read_at=timezone.now())
    return JsonResponse(_unread_stats(request))
