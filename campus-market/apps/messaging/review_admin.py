from datetime import datetime, time

from django import forms
from django.contrib.admin import ModelAdmin, display
from django.contrib.admin.utils import unquote
from django.contrib.admin.views.main import ChangeList
from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied, ValidationError
from django.db.models import Exists, Max, OuterRef, Q
from django.http import Http404, HttpResponseBadRequest
from django.shortcuts import get_object_or_404
from django.template.response import TemplateResponse
from django.utils import timezone
from django.utils.dateparse import parse_date, parse_datetime

from apps.catalog.models import Item
from apps.messaging.models import Conversation, ConversationAccess, Message

CONVERSATION_FILTER_PARAMS = (
    "user",
    "participant",
    "party",
    "owner",
    "owner__id__exact",
    "initiator",
    "initiator__id__exact",
    "item",
    "item_id",
    "item__id__exact",
    "message_after",
    "start",
    "created_after",
    "after",
    "messages__created_at__gte",
    "message_before",
    "end",
    "created_before",
    "before",
    "messages__created_at__lte",
)


class ConversationChangeList(ChangeList):
    def get_filters_params(self, params=None):
        lookup_params = super().get_filters_params(params)
        for name in CONVERSATION_FILTER_PARAMS:
            lookup_params.pop(name, None)
        return lookup_params


def _parse_datetime_filter(value, *, end=False):
    value = value.strip()
    if not value:
        return None
    date_value = parse_date(value)
    if date_value is not None:
        parsed = datetime.combine(date_value, time.max if end else time.min)
    else:
        parsed = parse_datetime(value)
        if parsed is None:
            raise ValueError
    if timezone.is_naive(parsed):
        parsed = timezone.make_aware(parsed, timezone.get_current_timezone())
    return parsed


class ConversationFilterForm(forms.Form):
    user = forms.ModelChoiceField(
        label="会话参与者",
        queryset=get_user_model().objects.order_by("username"),
        required=False,
        empty_label="全部用户",
    )
    item = forms.ModelChoiceField(
        label="物品",
        queryset=Item.objects.order_by("id"),
        required=False,
        empty_label="全部物品",
    )
    message_after = forms.CharField(
        label="消息时间从",
        required=False,
        widget=forms.TextInput(attrs={"placeholder": "YYYY-MM-DD 或 YYYY-MM-DD HH:MM"}),
    )
    message_before = forms.CharField(
        label="消息时间到",
        required=False,
        widget=forms.TextInput(attrs={"placeholder": "YYYY-MM-DD 或 YYYY-MM-DD HH:MM"}),
    )


class ConversationReviewAdmin(ModelAdmin):
    query_label = "私信会话"
    actions = None
    list_per_page = 30
    list_display = ("id", "owner", "initiator", "subject", "latest_message_time")
    change_list_template = "admin/messaging/conversation_change_list.html"

    @display(description="物品 / 类型")
    def subject(self, conversation):
        return conversation.item or "个人私信"

    def get_changelist(self, request, **kwargs):
        return ConversationChangeList

    def _can_view(self, request):
        user = request.user
        return bool(
            user.is_active and user.is_staff and user.has_perm("messaging.view_conversation")
        )

    def has_module_permission(self, request):
        return self._can_view(request)

    def has_view_permission(self, request, obj=None):
        return self._can_view(request)

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False

    @staticmethod
    def _first_value(params, *names):
        for name in names:
            value = params.get(name)
            if value is not None and value.strip():
                return value.strip()
        return ""

    def _filter_values(self, request):
        params = request.GET
        return {
            "user": self._first_value(params, "user", "participant", "party"),
            "owner": self._first_value(params, "owner", "owner__id__exact"),
            "initiator": self._first_value(params, "initiator", "initiator__id__exact"),
            "item": self._first_value(params, "item", "item_id", "item__id__exact"),
            "message_after": self._first_value(
                params,
                "message_after",
                "start",
                "created_after",
                "after",
                "messages__created_at__gte",
            ),
            "message_before": self._first_value(
                params,
                "message_before",
                "end",
                "created_before",
                "before",
                "messages__created_at__lte",
            ),
        }

    def _apply_filters(self, request, queryset):
        values = self._filter_values(request)
        if values["user"]:
            user_value = values["user"]
            if user_value.isdigit():
                condition = Q(owner_id=user_value) | Q(initiator_id=user_value)
            else:
                condition = Q(owner__username=user_value) | Q(initiator__username=user_value)
            queryset = queryset.filter(condition)

        for field in ("owner", "initiator"):
            value = values[field]
            if not value:
                continue
            if value.isdigit():
                queryset = queryset.filter(**{f"{field}_id": value})
            else:
                queryset = queryset.filter(**{f"{field}__username": value})

        if values["item"]:
            item_value = values["item"]
            if item_value.isdigit():
                queryset = queryset.filter(item_id=item_value)
            else:
                queryset = queryset.filter(item__name=item_value)

        after = _parse_datetime_filter(values["message_after"])
        before = _parse_datetime_filter(values["message_before"], end=True)
        message_conditions = Q()
        if after:
            message_conditions &= Q(created_at__gte=after)
        if before:
            message_conditions &= Q(created_at__lte=before)
        if message_conditions:
            queryset = queryset.filter(
                Exists(Message.objects.filter(message_conditions, conversation_id=OuterRef("pk")))
            )
        return queryset

    def get_queryset(self, request):
        queryset = (
            super()
            .get_queryset(request)
            .select_related("item", "owner", "initiator")
            .annotate(latest_message_at=Max("messages__created_at"))
        )
        return self._apply_filters(request, queryset)

    @display(description="最近消息时间", ordering="latest_message_at")
    def latest_message_time(self, conversation):
        return conversation.latest_message_at

    def changelist_view(self, request, extra_context=None):
        if not self._can_view(request):
            raise PermissionDenied
        values = self._filter_values(request)
        try:
            _parse_datetime_filter(values["message_after"])
            _parse_datetime_filter(values["message_before"], end=True)
        except ValueError:
            return HttpResponseBadRequest("请输入有效日期，格式为 YYYY-MM-DD 或 YYYY-MM-DD HH:MM。")
        filter_form = ConversationFilterForm(
            initial={
                "user": values["user"],
                "item": values["item"],
                "message_after": values["message_after"],
                "message_before": values["message_before"],
            }
        )
        return super().changelist_view(
            request,
            {
                "title": self.query_label,
                "filter_form": filter_form,
                **(extra_context or {}),
            },
        )

    def change_view(self, request, object_id, form_url="", extra_context=None):
        if not self._can_view(request):
            raise PermissionDenied
        if request.method != "GET":
            raise PermissionDenied
        try:
            object_id = self.model._meta.pk.to_python(unquote(object_id))
        except (TypeError, ValueError, ValidationError):
            raise Http404 from None
        conversation = get_object_or_404(
            Conversation.objects.select_related("item", "owner", "initiator"),
            pk=object_id,
        )
        ConversationAccess.objects.create(conversation=conversation, reviewer=request.user)
        request.current_app = self.admin_site.name
        context = {
            **self.admin_site.each_context(request),
            "title": f"查看{self.query_label}",
            "conversation": conversation,
            "thread_messages": conversation.messages.select_related("sender", "recipient").order_by(
                "id"
            ),
            **(extra_context or {}),
        }
        return TemplateResponse(request, "admin/messaging/conversation_detail.html", context)
