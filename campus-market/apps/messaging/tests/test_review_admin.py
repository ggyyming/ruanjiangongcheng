from datetime import UTC, datetime

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.test import TestCase
from django.urls import reverse
from django.utils import formats, timezone

from apps.catalog.tests import make_item
from apps.messaging.models import Conversation, ConversationAccess, Message

User = get_user_model()
CHANGELIST_URL_NAME = "market_data:messaging_conversation_changelist"
CHANGE_URL_NAME = "market_data:messaging_conversation_change"
ADD_URL_NAME = "market_data:messaging_conversation_add"
DELETE_URL_NAME = "market_data:messaging_conversation_delete"


def _local_datetime(year, month, day, hour=0, minute=0):
    return timezone.make_aware(
        datetime(year, month, day, hour, minute), timezone.get_current_timezone()
    )


class ConversationReviewAdminTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.owner = User.objects.create_user(username="owner")
        cls.initiator_a = User.objects.create_user(username="initiator_a")
        cls.initiator_b = User.objects.create_user(username="initiator_b")
        cls.outsider = User.objects.create_user(username="outsider")
        cls.staff_without_perm = User.objects.create_user(
            username="staff_without_perm", is_staff=True
        )
        cls.reviewer = User.objects.create_user(username="reviewer", is_staff=True)
        view_permission = Permission.objects.get(
            content_type__app_label="messaging", codename="view_conversation"
        )
        cls.reviewer.user_permissions.add(view_permission)
        cls.superuser = User.objects.create_superuser(
            username="superuser", email="super@example.com", password="x"
        )

        cls.item_a = make_item(cls.owner, name="会话物品A")
        cls.item_b = make_item(cls.owner, name="会话物品B")
        cls.thread_a = Conversation.objects.create(
            item=cls.item_a, owner=cls.owner, initiator=cls.initiator_a
        )
        cls.thread_b = Conversation.objects.create(
            item=cls.item_b, owner=cls.owner, initiator=cls.initiator_b
        )
        cls.msg_a1 = Message.objects.create(
            conversation=cls.thread_a,
            sender=cls.initiator_a,
            recipient=cls.owner,
            body="会话A第一条消息",
        )
        cls.msg_a2 = Message.objects.create(
            conversation=cls.thread_a,
            sender=cls.owner,
            recipient=cls.initiator_a,
            body="会话A第二条消息",
        )
        cls.msg_b1 = Message.objects.create(
            conversation=cls.thread_b,
            sender=cls.initiator_b,
            recipient=cls.owner,
            body="会话B第一条消息",
        )

    def _result_ids(self, response):
        self.assertEqual(response.status_code, 200, getattr(response, "url", ""))
        return [conversation.pk for conversation in response.context["cl"].result_list]

    def test_non_staff_user_is_redirected_and_not_recorded(self):
        self.client.force_login(self.outsider)
        for url_name, args in (
            (CHANGELIST_URL_NAME, []),
            (CHANGE_URL_NAME, [self.thread_a.pk]),
        ):
            url = reverse(url_name, args=args)
            response = self.client.get(url)
            self.assertRedirects(
                response,
                f"{reverse('market_data:login')}?next={url}",
                fetch_redirect_response=False,
            )
        self.assertFalse(ConversationAccess.objects.exists())

    def test_staff_without_permission_cannot_see_menu_list_or_detail(self):
        self.assertFalse(self.staff_without_perm.has_perm("messaging.view_conversation"))
        self.client.force_login(self.staff_without_perm)

        index = self.client.get(reverse("market_data:index"))
        self.assertNotContains(index, "私信会话")

        list_response = self.client.get(reverse(CHANGELIST_URL_NAME))
        self.assertEqual(list_response.status_code, 403)

        detail_response = self.client.get(reverse(CHANGE_URL_NAME, args=[self.thread_a.pk]))
        self.assertEqual(detail_response.status_code, 403)
        self.assertNotIn(self.msg_a1.body, detail_response.content.decode())
        self.assertFalse(ConversationAccess.objects.exists())

    def test_authorized_staff_can_view_menu_list_and_detail(self):
        self.assertTrue(self.reviewer.has_perm("messaging.view_conversation"))
        self.client.force_login(self.reviewer)

        index = self.client.get(reverse("market_data:index"))
        self.assertContains(index, "私信会话")
        self.assertContains(index, reverse(CHANGELIST_URL_NAME))

        list_response = self.client.get(reverse(CHANGELIST_URL_NAME))
        self.assertEqual(list_response.status_code, 200)
        self.assertContains(list_response, self.owner.username)
        self.assertContains(list_response, self.initiator_a.username)
        self.assertContains(list_response, self.item_a.name)
        self.assertNotContains(list_response, self.msg_a1.body)
        self.assertNotContains(list_response, self.msg_a2.body)
        self.assertFalse(ConversationAccess.objects.exists())

        detail_response = self.client.get(reverse(CHANGE_URL_NAME, args=[self.thread_a.pk]))
        self.assertEqual(detail_response.status_code, 200)
        self.assertContains(detail_response, self.msg_a1.body)
        self.assertContains(detail_response, self.msg_a2.body)
        access = ConversationAccess.objects.get()
        self.assertEqual(access.conversation, self.thread_a)
        self.assertEqual(access.reviewer, self.reviewer)
        self.assertIsNotNone(access.viewed_at)

    def test_changelist_shows_latest_message_time_without_body(self):
        older = _local_datetime(2026, 12, 17, 8, 0)
        latest = _local_datetime(2026, 12, 17, 9, 30)
        Message.objects.filter(pk=self.msg_a1.pk).update(created_at=older)
        Message.objects.filter(pk=self.msg_a2.pk).update(created_at=latest)
        Message.objects.filter(pk=self.msg_b1.pk).update(created_at=older)
        self.client.force_login(self.reviewer)

        response = self.client.get(reverse(CHANGELIST_URL_NAME))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, formats.localize(timezone.localtime(latest)))
        self.assertNotContains(response, self.msg_a2.body)

    def test_filters_by_party_and_item(self):
        self.client.force_login(self.reviewer)

        owner_response = self.client.get(reverse(CHANGELIST_URL_NAME), {"user": self.owner.pk})
        self.assertEqual(
            set(self._result_ids(owner_response)),
            {self.thread_a.pk, self.thread_b.pk},
        )

        initiator_response = self.client.get(
            reverse(CHANGELIST_URL_NAME), {"user": self.initiator_a.pk}
        )
        self.assertEqual(self._result_ids(initiator_response), [self.thread_a.pk])

        item_response = self.client.get(reverse(CHANGELIST_URL_NAME), {"item": self.item_b.pk})
        self.assertEqual(self._result_ids(item_response), [self.thread_b.pk])

        initiator_field_response = self.client.get(
            reverse(CHANGELIST_URL_NAME), {"initiator": self.initiator_b.pk}
        )
        self.assertEqual(self._result_ids(initiator_field_response), [self.thread_b.pk])

    def test_message_time_range_filter_lists_conversation_once_and_keeps_history(self):
        outside = _local_datetime(2026, 12, 16, 22, 0)
        in_range_first = _local_datetime(2026, 12, 17, 9, 0)
        in_range_second = _local_datetime(2026, 12, 17, 10, 0)
        Message.objects.filter(pk=self.msg_a1.pk).update(created_at=in_range_first)
        Message.objects.filter(pk=self.msg_a2.pk).update(created_at=in_range_second)
        Message.objects.filter(pk=self.msg_b1.pk).update(created_at=outside)
        history_message = Message.objects.create(
            conversation=self.thread_a,
            sender=self.initiator_a,
            recipient=self.owner,
            body="区间外的会话历史",
        )
        Message.objects.filter(pk=history_message.pk).update(created_at=outside)

        self.client.force_login(self.reviewer)
        response = self.client.get(
            reverse(CHANGELIST_URL_NAME),
            {"message_after": "2026-12-17", "message_before": "2026-12-17"},
        )
        self.assertEqual(self._result_ids(response), [self.thread_a.pk])

        detail_response = self.client.get(reverse(CHANGE_URL_NAME, args=[self.thread_a.pk]))
        self.assertEqual(detail_response.status_code, 200)
        self.assertEqual(
            [message.pk for message in detail_response.context["thread_messages"]],
            [self.msg_a1.pk, self.msg_a2.pk, history_message.pk],
        )
        self.assertContains(detail_response, self.msg_a1.body)
        self.assertContains(detail_response, self.msg_a2.body)
        self.assertContains(detail_response, history_message.body)

    def test_invalid_date_does_not_return_unfiltered_conversations(self):
        self.client.force_login(self.reviewer)
        for date in ("2026-02-30", "无效日期"):
            response = self.client.get(reverse(CHANGELIST_URL_NAME), {"message_after": date})
            self.assertContains(response, "请输入有效日期", status_code=400)

    def test_message_time_filter_uses_project_timezone(self):
        Message.objects.filter(pk=self.msg_a1.pk).update(
            created_at=_local_datetime(2025, 1, 1, 0, 0)
        )
        Message.objects.filter(pk=self.msg_a2.pk).update(
            created_at=_local_datetime(2025, 1, 1, 0, 1)
        )
        Message.objects.filter(pk=self.msg_b1.pk).update(
            created_at=datetime(2026, 12, 17, 17, 0, tzinfo=UTC)
        )

        self.client.force_login(self.reviewer)
        response = self.client.get(
            reverse(CHANGELIST_URL_NAME),
            {"start": "2026-12-18", "end": "2026-12-18"},
        )
        self.assertEqual(self._result_ids(response), [self.thread_b.pk])

        previous_day_response = self.client.get(
            reverse(CHANGELIST_URL_NAME),
            {"start": "2026-12-17", "end": "2026-12-17"},
        )
        self.assertEqual(self._result_ids(previous_day_response), [])

    def test_detail_escapes_body_logs_every_open_and_does_not_mark_read(self):
        escaped_body = '<script>alert("x")</script>'
        Message.objects.filter(pk=self.msg_a1.pk).update(body=escaped_body)
        Message.objects.filter(pk=self.msg_a1.pk).update(read_at=None)
        Message.objects.filter(pk=self.msg_a2.pk).update(read_at=None)
        self.client.force_login(self.reviewer)

        for _ in range(2):
            response = self.client.get(reverse(CHANGE_URL_NAME, args=[self.thread_a.pk]))
            self.assertEqual(response.status_code, 200)
            self.assertContains(response, "&lt;script&gt;alert(&quot;x&quot;)&lt;/script&gt;")
            self.assertNotContains(response, escaped_body)

        self.assertEqual(
            ConversationAccess.objects.filter(
                conversation=self.thread_a, reviewer=self.reviewer
            ).count(),
            2,
        )
        for message_id in (self.msg_a1.pk, self.msg_a2.pk):
            message = Message.objects.get(pk=message_id)
            self.assertIsNone(message.read_at)
        self.assertEqual(Message.objects.get(pk=self.msg_a1.pk).body, escaped_body)

    def test_detail_shows_parties_time_and_id_order(self):
        first_time = _local_datetime(2026, 12, 17, 8, 15)
        second_time = _local_datetime(2026, 12, 17, 8, 45)
        Message.objects.filter(pk=self.msg_a1.pk).update(created_at=first_time)
        Message.objects.filter(pk=self.msg_a2.pk).update(created_at=second_time)
        self.client.force_login(self.reviewer)

        response = self.client.get(reverse(CHANGE_URL_NAME, args=[self.thread_a.pk]))
        self.assertContains(response, "2026-12-17 08:15:00")
        self.assertContains(response, "2026-12-17 08:45:00")
        self.assertContains(response, self.initiator_a.username)
        self.assertContains(response, self.owner.username)
        self.assertEqual(
            [message.pk for message in response.context["thread_messages"]],
            [self.msg_a1.pk, self.msg_a2.pk],
        )

    def test_writes_are_forbidden_for_authorized_staff_and_superuser(self):
        detail_url = reverse(CHANGE_URL_NAME, args=[self.thread_a.pk])
        delete_url = reverse(DELETE_URL_NAME, args=[self.thread_a.pk])
        add_url = reverse(ADD_URL_NAME)

        for user in (self.reviewer, self.superuser):
            with self.subTest(user=user.username):
                self.client.force_login(user)
                self.assertTrue(user.is_superuser or user.has_perm("messaging.view_conversation"))
                if user.is_superuser:
                    self.assertEqual(self.client.get(detail_url).status_code, 200)
                self.assertEqual(
                    self.client.post(detail_url, {"body": "越权修改"}).status_code, 403
                )
                self.assertEqual(self.client.post(delete_url).status_code, 403)
                self.assertEqual(self.client.get(add_url).status_code, 403)

        self.assertTrue(Conversation.objects.filter(pk=self.thread_a.pk).exists())
        self.assertEqual(Message.objects.get(pk=self.msg_a1.pk).body, self.msg_a1.body)
        self.assertEqual(ConversationAccess.objects.filter(conversation=self.thread_a).count(), 1)

    def test_message_and_access_models_are_not_registered(self):
        from config.data_admin import data_site

        self.assertIn(Conversation, data_site._registry)
        self.assertNotIn(Message, data_site._registry)
        self.assertNotIn(ConversationAccess, data_site._registry)
        self.assertIsNone(data_site._registry[Conversation].actions)
