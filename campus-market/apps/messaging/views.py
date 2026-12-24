"""私信页面（A1）。

- ``list``：本人的会话列表，按末条消息 ID 降序。
- ``start``：从物品发起首次咨询；已有会话则跳转详情。
- ``detail``：本人的会话详情与回复。

列表与详情的 GET 支持 ``?fragment=1``，仅返回对应根节点 HTML，供 B 轮询刷新。
"""

from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.db.models import Q
from django.http import Http404
from django.shortcuts import redirect, render

from apps.accounts.services import is_verified
from apps.catalog.models import Item
from apps.catalog.services import can_display
from apps.messaging import services
from apps.messaging.forms import MessageForm
from apps.messaging.models import Conversation


def _other_party(conversation, user):
    return conversation.owner if user.id == conversation.initiator_id else conversation.initiator


@login_required
def conversation_list(request):
    fragment = request.GET.get("fragment") == "1"
    conversations = list(
        Conversation.objects.filter(Q(owner=request.user) | Q(initiator=request.user))
        .select_related("item", "owner", "initiator")
        .prefetch_related("messages")
    )
    entries = []
    for conversation in conversations:
        messages = conversation.messages.order_by("id")
        entries.append(
            {
                "conversation": conversation,
                "other": _other_party(conversation, request.user),
                "last": messages.last(),
            }
        )
    entries.sort(key=lambda e: e["last"].id if e["last"] else -1, reverse=True)
    template = (
        "messaging/dm_list_fragment.html" if fragment else "messaging/conversation_list.html"
    )
    return render(request, template, {"entries": entries, "fragment": fragment})


@login_required
def conversation_start(request, item_id):
    item = Item.objects.select_related("owner").filter(pk=item_id).first()
    if item is None:
        raise Http404("物品不存在。")
    if not is_verified(user_id=request.user.id):
        raise PermissionDenied("仅已通过校内身份审核的用户可发起咨询。")
    if item.owner_id == request.user.id:
        raise PermissionDenied("不能联系自己发布的物品。")
    if not can_display(item_id=item.id):
        raise PermissionDenied("该物品当前不可发起咨询。")

    existing = Conversation.objects.filter(
        item=item, owner=item.owner, initiator=request.user
    ).first()
    if existing:
        return redirect("messaging:detail", conversation_id=existing.id)

    form = MessageForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        try:
            message = services.send_message(
                actor=request.user, body=form.cleaned_data["body"], item_id=item.id
            )
        except ValidationError as exc:
            form.add_error("body", exc.messages)
        else:
            return redirect("messaging:detail", conversation_id=message.conversation_id)

    return render(request, "messaging/conversation_start.html", {"item": item, "form": form})


@login_required
def conversation_detail(request, conversation_id):
    fragment = request.GET.get("fragment") == "1"
    conversation = (
        Conversation.objects.filter(
            Q(owner=request.user) | Q(initiator=request.user), pk=conversation_id
        )
        .select_related("item", "owner", "initiator")
        .first()
    )
    if conversation is None:
        raise Http404("会话不存在。")

    messages = list(conversation.messages.order_by("id"))
    form = MessageForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        try:
            services.send_message(
                actor=request.user,
                body=form.cleaned_data["body"],
                conversation_id=conversation.id,
            )
        except ValidationError as exc:
            form.add_error("body", exc.messages)
        else:
            return redirect("messaging:detail", conversation_id=conversation.id)

    context = {
        "conversation": conversation,
        "messages": messages,
        "other": _other_party(conversation, request.user),
        "last_message_id": messages[-1].id if messages else None,
        "form": form,
        "fragment": fragment,
    }
    template = (
        "messaging/dm_thread_fragment.html"
        if fragment
        else "messaging/conversation_detail.html"
    )
    return render(request, template, context)
