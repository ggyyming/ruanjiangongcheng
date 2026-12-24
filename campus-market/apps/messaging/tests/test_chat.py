"""私信发送与页面测试，使用实际敏感词检查。"""

from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied, ValidationError
from django.http import Http404
from django.test import TestCase
from django.urls import reverse

from apps.catalog.models import Item
from apps.catalog.tests import approve, make_item
from apps.messaging import services
from apps.messaging.models import Conversation, Message

User = get_user_model()


class SendMessageTests(TestCase):
    def setUp(self):
        self.owner = User.objects.create_user(username="owner")
        self.buyer = User.objects.create_user(username="buyer")
        approve(self.owner)
        approve(self.buyer)
        self.item = make_item(self.owner)

    def test_first_message_creates_conversation(self):
        message = services.send_message(actor=self.buyer, body="你好", item_id=self.item.id)
        self.assertEqual(message.sender_id, self.buyer.id)
        self.assertEqual(message.recipient_id, self.owner.id)
        self.assertEqual(message.body, "你好")
        conversation = Conversation.objects.get(
            item=self.item, owner=self.owner, initiator=self.buyer
        )
        self.assertEqual(message.conversation_id, conversation.id)

    def test_blank_body_rejected_without_conversation(self):
        with self.assertRaises(ValidationError) as ctx:
            services.send_message(actor=self.buyer, body="   ", item_id=self.item.id)
        self.assertEqual(ctx.exception.code, "invalid_body")
        self.assertEqual(Conversation.objects.count(), 0)
        self.assertEqual(Message.objects.count(), 0)

    def test_overlong_body_rejected(self):
        with self.assertRaises(ValidationError) as ctx:
            services.send_message(actor=self.buyer, body="好" * 501, item_id=self.item.id)
        self.assertEqual(ctx.exception.code, "invalid_body")
        self.assertEqual(Conversation.objects.count(), 0)

    def test_sensitive_word_rejected_without_conversation(self):
        with self.assertRaises(ValidationError) as ctx:
            services.send_message(actor=self.buyer, body="测试禁词", item_id=self.item.id)
        self.assertEqual(ctx.exception.code, "sensitive_word")
        self.assertEqual(Conversation.objects.count(), 0)
        self.assertEqual(Message.objects.count(), 0)

    def test_boundary_lengths_succeed(self):
        one = services.send_message(actor=self.buyer, body="好", item_id=self.item.id)
        self.assertEqual(one.body, "好")
        five_hundred = services.send_message(
            actor=self.buyer, body="好" * 500, conversation_id=one.conversation_id
        )
        self.assertEqual(len(five_hundred.body), 500)

    def test_reply_keeps_roles(self):
        first = services.send_message(actor=self.buyer, body="你好", item_id=self.item.id)
        reply = services.send_message(
            actor=self.owner, body="在的", conversation_id=first.conversation_id
        )
        self.assertEqual(reply.sender_id, self.owner.id)
        self.assertEqual(reply.recipient_id, self.buyer.id)
        self.assertEqual(reply.conversation_id, first.conversation_id)

    def test_second_item_creates_new_conversation(self):
        first = services.send_message(actor=self.buyer, body="你好", item_id=self.item.id)
        item2 = make_item(self.owner, name="第二件物品")
        second = services.send_message(actor=self.buyer, body="这个呢", item_id=item2.id)
        self.assertNotEqual(second.conversation_id, first.conversation_id)
        self.assertEqual(Conversation.objects.count(), 2)

    def test_non_participant_cannot_reply(self):
        first = services.send_message(actor=self.buyer, body="你好", item_id=self.item.id)
        third = User.objects.create_user(username="third")
        approve(third)
        with self.assertRaises(Http404):
            services.send_message(actor=third, body="插话", conversation_id=first.conversation_id)

    def test_unverified_cannot_send(self):
        stranger = User.objects.create_user(username="stranger")
        with self.assertRaises(PermissionDenied):
            services.send_message(actor=stranger, body="你好", item_id=self.item.id)

    def test_owner_cannot_contact_self(self):
        with self.assertRaises(PermissionDenied):
            services.send_message(actor=self.owner, body="自聊", item_id=self.item.id)

    def test_offline_item_cannot_start_but_can_reply(self):
        first = services.send_message(actor=self.buyer, body="你好", item_id=self.item.id)
        offline_item = self.item
        offline_item.display_status = Item.DisplayStatus.OFFLINE
        offline_item.save(update_fields=["display_status"])
        with self.assertRaises(PermissionDenied):
            services.send_message(actor=self.buyer, body="还在吗", item_id=offline_item.id)
        reply = services.send_message(
            actor=self.buyer, body="还能回复吗", conversation_id=first.conversation_id
        )
        self.assertEqual(reply.conversation_id, first.conversation_id)

    def test_target_must_be_exactly_one(self):
        with self.assertRaises(ValidationError) as ctx:
            services.send_message(actor=self.buyer, body="你好")
        self.assertEqual(ctx.exception.code, "invalid_target")
        with self.assertRaises(ValidationError):
            services.send_message(
                actor=self.buyer, body="你好", item_id=self.item.id, conversation_id=1
            )

    def test_nonexistent_target_404(self):
        with self.assertRaises(Http404):
            services.send_message(actor=self.buyer, body="你好", item_id=99999)
        with self.assertRaises(Http404):
            services.send_message(actor=self.buyer, body="你好", conversation_id=99999)


class MessagingViewTests(TestCase):
    def setUp(self):
        self.owner = User.objects.create_user(username="owner")
        self.buyer = User.objects.create_user(username="buyer")
        approve(self.owner)
        approve(self.buyer)
        self.item = make_item(self.owner)
        first = services.send_message(actor=self.buyer, body="你好", item_id=self.item.id)
        self.conversation = Conversation.objects.get(pk=first.conversation_id)

    def test_list_has_dm_list_node(self):
        self.client.force_login(self.owner)
        resp = self.client.get(reverse("messaging:consultations"))
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, 'id="dm-list"')
        self.assertContains(resp, f'data-dm-unread="{self.conversation.id}"')

    def test_list_fragment_omits_form(self):
        self.client.force_login(self.owner)
        resp = self.client.get(reverse("messaging:consultations"), {"fragment": "1"})
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, 'id="dm-list"')
        self.assertNotContains(resp, "<form")

    def test_detail_has_dm_thread_node(self):
        self.client.force_login(self.owner)
        resp = self.client.get(reverse("messaging:detail", args=[self.conversation.id]))
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, 'id="dm-thread"')
        self.assertContains(resp, f'data-conversation-id="{self.conversation.id}"')

    def test_detail_fragment_omits_form(self):
        self.client.force_login(self.owner)
        resp = self.client.get(
            reverse("messaging:detail", args=[self.conversation.id]), {"fragment": "1"}
        )
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, 'id="dm-thread"')
        self.assertNotContains(resp, "<form")

    def test_third_party_gets_404(self):
        third = User.objects.create_user(username="third")
        approve(third)
        self.client.force_login(third)
        resp = self.client.get(reverse("messaging:detail", args=[self.conversation.id]))
        self.assertEqual(resp.status_code, 404)

    def test_unverified_start_gets_403(self):
        stranger = User.objects.create_user(username="stranger")
        self.client.force_login(stranger)
        resp = self.client.get(reverse("messaging:start", args=[self.item.id]))
        self.assertEqual(resp.status_code, 403)

    def test_owner_start_gets_403(self):
        self.client.force_login(self.owner)
        resp = self.client.get(reverse("messaging:start", args=[self.item.id]))
        self.assertEqual(resp.status_code, 403)

    def test_start_redirects_when_conversation_exists(self):
        self.client.force_login(self.buyer)
        resp = self.client.get(reverse("messaging:start", args=[self.item.id]))
        self.assertRedirects(resp, reverse("messaging:detail", args=[self.conversation.id]))

    def test_html_body_escaped(self):
        services.send_message(
            actor=self.owner,
            body='<script>alert("x")</script>',
            conversation_id=self.conversation.id,
        )
        self.client.force_login(self.owner)
        resp = self.client.get(reverse("messaging:detail", args=[self.conversation.id]))
        self.assertNotContains(resp, "<script>alert")
        self.assertContains(resp, "&lt;script&gt;")

    def test_post_reply_success_redirects(self):
        self.client.force_login(self.owner)
        before = Message.objects.count()
        resp = self.client.post(
            reverse("messaging:detail", args=[self.conversation.id]), {"body": "在的"}
        )
        self.assertRedirects(resp, reverse("messaging:detail", args=[self.conversation.id]))
        self.assertEqual(Message.objects.count(), before + 1)

    def test_post_sensitive_reply_keeps_state(self):
        self.client.force_login(self.owner)
        before = Message.objects.count()
        resp = self.client.post(
            reverse("messaging:detail", args=[self.conversation.id]), {"body": "dEmOwOrD"}
        )
        self.assertContains(resp, "消息包含敏感词")
        self.assertContains(resp, "dEmOwOrD")
        self.assertEqual(Message.objects.count(), before)
