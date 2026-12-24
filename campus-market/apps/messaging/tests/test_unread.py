"""B 包接口测试：私信未读统计与已读提交（验收 B-02/B-03/B-04/B-06）。

测试直接用 Django ORM 建会话和消息，不调用 A 的发送服务。
"""

from django.contrib.auth import get_user_model
from django.test import Client, TestCase
from django.urls import reverse

from apps.catalog.models import Item
from apps.loans.models import Notification
from apps.messaging.models import Conversation, Message

User = get_user_model()

UNREAD_URL = reverse("messaging:unread")
READ_URL = reverse("messaging:read")


class UnreadApiTest(TestCase):
    def setUp(self):
        self.owner = User.objects.create_user(username="乙", password="x123456")
        self.buyer_a = User.objects.create_user(username="甲", password="x123456")
        self.buyer_c = User.objects.create_user(username="丙", password="x123456")
        self.staff = User.objects.create_user(username="admin", password="x123456", is_staff=True)
        self.item = Item.objects.create(
            owner=self.owner,
            name="示例物品",
            category="数码",
            description="测试用物品",
            flow_type=Item.FlowType.SALE,
            price="10.00",
            owner_nickname="乙",
            campus_area="东区",
        )
        self.conv11 = Conversation.objects.create(
            item=self.item, owner=self.owner, initiator=self.buyer_a
        )
        self.conv12 = Conversation.objects.create(
            item=self.item, owner=self.owner, initiator=self.buyer_c
        )
        self.m101 = Message.objects.create(
            conversation=self.conv11, sender=self.buyer_a, recipient=self.owner, body="第一条"
        )
        self.m102 = Message.objects.create(
            conversation=self.conv11, sender=self.buyer_a, recipient=self.owner, body="第二条"
        )
        self.m103 = Message.objects.create(
            conversation=self.conv12, sender=self.buyer_c, recipient=self.owner, body="第三条"
        )

    def conv_key(self, conversation):
        return str(conversation.id)

    # ---- B-02：统计只认本人收件，总数是消息数 ----

    def test_unread_stats_shape_and_per_recipient(self):
        self.client.force_login(self.owner)
        resp = self.client.get(UNREAD_URL)
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(
            resp.json(),
            {
                "total": 3,
                "by_conversation": {
                    self.conv_key(self.conv11): 2,
                    self.conv_key(self.conv12): 1,
                },
            },
        )
        # 仅查看统计不标记已读
        for message in (self.m101, self.m102, self.m103):
            message.refresh_from_db()
            self.assertIsNone(message.read_at)

    def test_outgoing_message_not_counted_for_sender(self):
        """B-02：乙发出的消息不计入乙的统计，计入甲的统计；丙看不到乙的统计。"""
        Message.objects.create(
            conversation=self.conv11, sender=self.owner, recipient=self.buyer_a, body="乙的回复"
        )
        self.client.force_login(self.owner)
        resp = self.client.get(UNREAD_URL)
        self.assertEqual(resp.json()["total"], 3)

        self.client.force_login(self.buyer_a)
        resp = self.client.get(UNREAD_URL)
        self.assertEqual(
            resp.json(),
            {"total": 1, "by_conversation": {self.conv_key(self.conv11): 1}},
        )

        self.client.force_login(self.buyer_c)
        resp = self.client.get(UNREAD_URL)
        self.assertEqual(resp.json(), {"total": 0, "by_conversation": {}})

    # ---- B-03：一次条件更新到 through_id，重复提交不覆盖首次阅读时间 ----

    def test_read_marks_only_up_to_through_and_keeps_first_time(self):
        self.client.force_login(self.owner)
        resp = self.client.post(
            READ_URL,
            {"conversation_id": self.conv11.id, "through_id": self.m102.id},
        )
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(
            resp.json(),
            {"total": 1, "by_conversation": {self.conv_key(self.conv12): 1}},
        )
        self.m101.refresh_from_db()
        self.m102.refresh_from_db()
        self.assertIsNotNone(self.m101.read_at)
        self.assertIsNotNone(self.m102.read_at)
        first_read_at = self.m101.read_at

        # 甲又发送 103、104（本会话内），乙再次提交 through=102
        m103_new = Message.objects.create(
            conversation=self.conv11, sender=self.buyer_a, recipient=self.owner, body="新来的"
        )
        m104 = Message.objects.create(
            conversation=self.conv11, sender=self.buyer_a, recipient=self.owner, body="又一条"
        )
        resp = self.client.post(
            READ_URL,
            {"conversation_id": self.conv11.id, "through_id": self.m102.id},
        )
        self.assertEqual(resp.status_code, 200)
        self.m101.refresh_from_db()
        self.m102.refresh_from_db()
        m103_new.refresh_from_db()
        m104.refresh_from_db()
        # 首次阅读时间不变，新消息仍未读
        self.assertEqual(self.m101.read_at, first_read_at)
        self.assertIsNone(m103_new.read_at)
        self.assertIsNone(m104.read_at)
        # 统计：会话 11 两条新消息 + 会话 12 一条
        self.assertEqual(
            resp.json(),
            {
                "total": 3,
                "by_conversation": {
                    self.conv_key(self.conv11): 2,
                    self.conv_key(self.conv12): 1,
                },
            },
        )

    def test_read_all_messages_clears_stats(self):
        self.client.force_login(self.owner)
        for conversation, through in (
            (self.conv11, self.m102),
            (self.conv12, self.m103),
        ):
            resp = self.client.post(
                READ_URL,
                {"conversation_id": conversation.id, "through_id": through.id},
            )
            self.assertEqual(resp.status_code, 200)
        resp = self.client.get(UNREAD_URL)
        self.assertEqual(resp.json(), {"total": 0, "by_conversation": {}})

    # ---- B-04：越权、编号、方法与 CSRF 拒绝 ----

    def test_third_party_cannot_read_conversation(self):
        self.client.force_login(self.buyer_c)
        resp = self.client.post(
            READ_URL,
            {"conversation_id": self.conv11.id, "through_id": self.m102.id},
        )
        self.assertEqual(resp.status_code, 404)
        self.m101.refresh_from_db()
        self.assertIsNone(self.m101.read_at)

    def test_anchor_message_must_belong_to_conversation(self):
        self.client.force_login(self.owner)
        # 103 属于会话 12，不能作为会话 11 的锚点
        resp = self.client.post(
            READ_URL,
            {"conversation_id": self.conv11.id, "through_id": self.m103.id},
        )
        self.assertEqual(resp.status_code, 404)
        self.m101.refresh_from_db()
        self.assertIsNone(self.m101.read_at)

    def test_invalid_ids_rejected(self):
        self.client.force_login(self.owner)
        for payload in (
            {"conversation_id": "abc", "through_id": self.m102.id},
            {"conversation_id": self.conv11.id, "through_id": "abc"},
            {"conversation_id": "0", "through_id": self.m102.id},
            {"conversation_id": self.conv11.id, "through_id": "-5"},
            {"conversation_id": self.conv11.id},
            {"through_id": self.m102.id},
        ):
            resp = self.client.post(READ_URL, payload)
            self.assertEqual(resp.status_code, 400, payload)
        self.m101.refresh_from_db()
        self.assertIsNone(self.m101.read_at)

    def test_wrong_methods_rejected(self):
        self.client.force_login(self.owner)
        self.assertEqual(self.client.get(READ_URL).status_code, 405)
        self.assertEqual(self.client.post(UNREAD_URL).status_code, 405)
        self.m101.refresh_from_db()
        self.assertIsNone(self.m101.read_at)

    def test_unauthenticated_rejected(self):
        self.assertEqual(self.client.get(UNREAD_URL).status_code, 401)
        self.assertEqual(
            self.client.post(
                READ_URL,
                {"conversation_id": self.conv11.id, "through_id": self.m102.id},
            ).status_code,
            401,
        )

    def test_staff_cannot_read_other_users_messages(self):
        self.client.force_login(self.staff)
        self.assertEqual(self.client.get(UNREAD_URL).json()["total"], 0)
        self.assertEqual(
            self.client.post(
                READ_URL,
                {"conversation_id": self.conv11.id, "through_id": self.m102.id},
            ).status_code,
            404,
        )

    def test_csrf_bypass_rejected(self):
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.owner)
        resp = client.post(
            READ_URL,
            {"conversation_id": self.conv11.id, "through_id": self.m102.id},
        )
        self.assertEqual(resp.status_code, 403)
        self.m101.refresh_from_db()
        self.assertIsNone(self.m101.read_at)

    # ---- B-06：与站内通知未读互不影响；管理员查看不触发用户端已读 ----

    def test_notification_unread_independent(self):
        notification = Notification.objects.create(
            recipient=self.owner,
            business_kind=Notification.Business.SYSTEM,
            event="test",
            title="业务通知",
        )
        self.client.force_login(self.owner)
        self.client.post(
            READ_URL,
            {"conversation_id": self.conv11.id, "through_id": self.m102.id},
        )
        self.client.post(
            READ_URL,
            {"conversation_id": self.conv12.id, "through_id": self.m103.id},
        )
        notification.refresh_from_db()
        self.assertIsNone(notification.read_at)
        # 管理员仅能查看自己的未读统计。
        self.client.force_login(self.staff)
        self.assertEqual(self.client.get(UNREAD_URL).json()["total"], 0)
        for message in (self.m101, self.m102, self.m103):
            message.refresh_from_db()
        self.assertIsNotNone(self.m101.read_at)
        self.assertIsNotNone(self.m102.read_at)
        self.assertIsNotNone(self.m103.read_at)


class UnreadApiWithCsrfClientTest(TestCase):
    """确认常规客户端（带 CSRF）POST 可正常工作。"""

    def setUp(self):
        self.user = User.objects.create_user(username="甲", password="x123456")
        self.owner = User.objects.create_user(username="乙", password="x123456")
        self.item = Item.objects.create(
            owner=self.owner,
            name="示例物品",
            category="数码",
            description="测试用物品",
            flow_type=Item.FlowType.SALE,
            price="10.00",
            owner_nickname="乙",
            campus_area="东区",
        )
        self.conversation = Conversation.objects.create(
            item=self.item, owner=self.owner, initiator=self.user
        )
        self.message = Message.objects.create(
            conversation=self.conversation, sender=self.user, recipient=self.owner, body="你好"
        )

    def test_read_with_csrf_token(self):
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.owner)
        # 先访问渲染 {% csrf_token %} 的页面获取 CSRF cookie
        client.get(reverse("items:list"))
        token = client.cookies["csrftoken"].value
        resp = client.post(
            READ_URL,
            {
                "conversation_id": self.conversation.id,
                "through_id": self.message.id,
            },
            headers={"X-CSRFToken": token},
        )
        self.assertEqual(resp.status_code, 200)
        self.message.refresh_from_db()
        self.assertIsNotNone(self.message.read_at)
