"""私信页面（A1）。

- ``list``：本人的会话列表，按末条消息 ID 降序。
- ``start``：从物品发起首次咨询；已有会话则跳转详情。
- ``detail``：本人的会话详情与回复。

列表与详情的 GET 支持 ``?fragment=1``，仅返回对应根节点 HTML，供 B 轮询刷新。
"""

from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.db.models import Max, Q
from django.http import Http404
from django.shortcuts import redirect, render

from apps.catalog.models import Item
from apps.catalog.services import can_display
from apps.messaging import services
from apps.messaging.forms import MessageForm, PersonalMessageForm
from apps.messaging.models import Conversation, Message


def _other_party(conversation, user):
    return conversation.owner if user.id == conversation.initiator_id else conversation.initiator


@login_required
def conversation_list(request, consultations=False):
    fragment = request.GET.get("fragment") == "1"
    conversations = list(
        Conversation.objects.filter(Q(owner=request.user) | Q(initiator=request.user))
        .filter(item__isnull=not consultations)
        .select_related("item", "owner", "initiator")
        .annotate(last_id=Max("messages__id"))
        .order_by("-last_id")
    )
    latest = Message.objects.in_bulk(c.last_id for c in conversations if c.last_id)
    entries = []
    for conversation in conversations:
        entries.append(
            {
                "conversation": conversation,
                "other": _other_party(conversation, request.user),
                "last": latest.get(conversation.last_id),
            }
        )
    template = "messaging/dm_list_fragment.html" if fragment else "messaging/conversation_list.html"
    context = {
        "entries": entries,
        "consultations": consultations,
        "can_send": not fragment and not consultations and services.can_send(request.user),
    }
    return render(request, template, context)


@login_required
def personal_start(request):
    if not services.can_send(request.user):
        raise PermissionDenied("仅管理员或已通过校内身份审核的用户可发起私信。")
    form = PersonalMessageForm(
        request.POST if request.method == "POST" else None,
        initial={"username": request.GET.get("username", "")},
    )
    if form.is_valid():
        try:
            message = services.send_message(actor=request.user, **form.cleaned_data)
        except ValidationError as exc:
            field = "username" if exc.code == "invalid_recipient" else "body"
            form.add_error(field, exc)
        else:
            return redirect("messaging:detail", conversation_id=message.conversation_id)
    return render(request, "messaging/conversation_start.html", {"form": form})


@login_required
def conversation_start(request, item_id):
    item = Item.objects.select_related("owner").filter(pk=item_id).first()
    if item is None:
        raise Http404("物品不存在。")
    if not services.can_send(request.user):
        raise PermissionDenied("仅管理员或已通过校内身份审核的用户可发起咨询。")
    if item.owner_id == request.user.id:
        raise PermissionDenied("不能联系自己发布的物品。")
    if not can_display(item_id=item.id):
        raise PermissionDenied("该物品当前不可发起咨询。")

    if request.method == "GET":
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

    messages = list(conversation.messages.select_related("sender").order_by("id"))
    context = {
        "can_send": not fragment and services.can_send(request.user),
        "conversation": conversation,
        "thread_messages": messages,
        "other": _other_party(conversation, request.user),
        "last_message_id": messages[-1].id if messages else None,
        "form": form,
        "fragment": fragment,
    }
    template = (
        "messaging/dm_thread_fragment.html" if fragment else "messaging/conversation_detail.html"
    )
    return render(request, template, context)
