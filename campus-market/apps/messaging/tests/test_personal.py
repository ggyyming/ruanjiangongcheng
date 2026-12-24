from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import IntegrityError, transaction
from django.test import TestCase
from django.urls import reverse

from apps.catalog.tests import approve, make_item
from apps.messaging.models import Conversation, ConversationAccess, Message
from apps.messaging.services import send_message

User = get_user_model()


class PersonalConversationTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.owner = User.objects.create_user(username="物主")
        cls.buyer = User.objects.create_user(username="咨询人")
        cls.admin = User.objects.create_user(username="管理员", is_staff=True, is_superuser=True)
        approve(cls.owner)
        approve(cls.buyer)
        cls.item = make_item(cls.owner)

    def test_staff_and_verified_users_share_personal_thread_in_both_directions(self):
        url = reverse("messaging:personal")
        self.client.force_login(self.admin)
        self.assertContains(self.client.get(reverse("messaging:list")), url)
        response = self.client.post(url, {"username": self.owner.username, "body": "管理员问候"})
        thread = Conversation.objects.get(item=None)
        detail = reverse("messaging:detail", args=[thread.pk])
        self.assertRedirects(response, detail)
        self.client.force_login(self.owner)
        response = self.client.post(url, {"username": self.admin.username, "body": "收到"})
        self.assertRedirects(response, detail)
        self.assertEqual(
            list(thread.messages.values_list("recipient_id", flat=True)),
            [self.owner.pk, self.admin.pk],
        )
        with self.assertRaises(IntegrityError), transaction.atomic():
            Conversation.objects.create(owner=self.admin, initiator=self.owner, item=None)
        self.client.force_login(self.admin)
        self.assertEqual(self.client.get(reverse("messaging:unread")).json()["total"], 1)
        self.assertRedirects(self.client.post(detail, {"body": "再见"}), detail)

    def test_cannot_send_to_self_missing_or_inactive_user_or_use_two_targets(self):
        User.objects.create_user(username="停用", is_active=False)
        self.client.force_login(self.buyer)
        for target in (self.buyer.username, "不存在", "停用"):
            response = self.client.post(
                reverse("messaging:personal"), {"username": target, "body": "你好"}
            )
            self.assertFormError(
                response.context["form"],
                "username",
                "不能给自己发私信。"
                if target == self.buyer.username
                else "找不到该用户，请核对用户名。",
            )
        with self.assertRaises(ValidationError):
            send_message(actor=self.buyer, username="物主", item_id=self.item.pk, body="你好")
        self.assertFalse(Conversation.objects.exists())

    def test_unverified_and_inactive_senders_blocked(self):
        for user in (
            User.objects.create_user(username="未认证"),
            User.objects.create_user(username="已停用", is_active=False, is_staff=True),
        ):
            with self.assertRaises(PermissionDenied):
                send_message(actor=user, username="物主", body="你好")
        self.client.force_login(User.objects.get(username="未认证"))
        self.assertEqual(
            self.client.post(
                reverse("messaging:personal"), {"username": "物主", "body": "你好"}
            ).status_code,
            403,
        )
        self.assertFalse(Conversation.objects.exists())

    def test_both_inboxes_and_read_counts_stay_separate_after_review(self):
        self.client.force_login(self.buyer)
        url = reverse("messaging:personal")
        blocked = self.client.post(url, {"username": "物主", "body": "测试禁词"})
        self.assertContains(blocked, "消息包含敏感词")
        self.assertFalse(Conversation.objects.exists())
        personal = send_message(actor=self.buyer, username="物主", body="私人问候")
        inquiry = send_message(actor=self.buyer, item_id=self.item.pk, body="物品咨询")
        other = send_message(actor=self.admin, item_id=self.item.pk, body="另一个咨询")
        self.client.force_login(self.admin)
        detail = reverse("messaging:detail", args=[personal.conversation_id])
        self.assertEqual(self.client.get(detail, {"fragment": 1}).status_code, 404)
        self.assertEqual(self.client.post(detail, {"body": "代发"}).status_code, 404)
        review = reverse(
            "market_data:messaging_conversation_change", args=[personal.conversation_id]
        )
        response = self.client.get(review)
        self.assertContains(response, "个人私信")
        self.assertContains(response, "私人问候")
        self.assertEqual(ConversationAccess.objects.get().reviewer, self.admin)
        self.assertFalse(Message.objects.filter(read_at__isnull=False).exists())

        self.client.force_login(self.owner)
        market = self.client.get(reverse("items:list"))
        self.assertContains(market, reverse("messaging:consultations"))
        self.assertContains(market, 'class="consultation-badge"', count=2)
        for params in ({}, {"fragment": 1}):
            inbox = self.client.get(reverse("messaging:list"), params)
            self.assertContains(inbox, "私人问候")
            self.assertNotContains(inbox, "物品咨询")
            consultations = self.client.get(reverse("messaging:consultations"), params)
            self.assertContains(consultations, "物品咨询")
            self.assertNotContains(consultations, "私人问候")
        stats = self.client.get(reverse("messaging:unread"), {"split": 1}).json()
        self.assertEqual((stats["total"], stats["consultations"]), (3, 2))
        for message, expected in ((inquiry, (2, 1)), (personal, (1, 1)), (other, (0, 0))):
            stats = self.client.post(
                reverse("messaging:read") + "?split=1",
                {"conversation_id": message.conversation_id, "through_id": message.pk},
            ).json()
            self.assertEqual((stats["total"], stats["consultations"]), expected)

    def test_staff_can_contact_owner_from_item_and_reuse_conversation(self):
        self.client.force_login(self.admin)
        url = reverse("messaging:start", args=[self.item.pk])
        self.assertContains(self.client.get(reverse("items:detail", args=[self.item.pk])), url)
        self.assertContains(self.client.post(url, {"body": "DemoWord"}), "消息包含敏感词")
        self.assertFalse(Conversation.objects.exists())
        first = self.client.post(url, {"body": "你好"})
        self.assertRedirects(self.client.post(url, {"body": "请问还在吗"}), first.url)
        self.assertEqual(Conversation.objects.get().messages.count(), 2)
        self.assertNotContains(self.client.get(first.url), "Message object")
