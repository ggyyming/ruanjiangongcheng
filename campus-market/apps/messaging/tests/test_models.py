from django.contrib.auth import get_user_model
from django.db import IntegrityError, transaction
from django.db.models.deletion import ProtectedError
from django.test import TestCase

from apps.catalog.tests import make_item
from apps.messaging.models import Conversation, ConversationAccess, Message


class MessagingModelTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        user = get_user_model()
        cls.owner = user.objects.create_user(username="owner")
        cls.initiator = user.objects.create_user(username="initiator")
        cls.item = make_item(cls.owner)
        cls.thread = Conversation.objects.create(
            item=cls.item, owner=cls.owner, initiator=cls.initiator
        )

    def test_conversation_is_unique_per_item_and_pair(self):
        with self.assertRaises(IntegrityError), transaction.atomic():
            Conversation.objects.create(item=self.item, owner=self.owner, initiator=self.initiator)
        Conversation.objects.create(
            item=make_item(self.owner), owner=self.owner, initiator=self.initiator
        )
        other = get_user_model().objects.create_user(username="other")
        Conversation.objects.create(item=self.item, owner=self.owner, initiator=other)
        self.assertEqual(Conversation.objects.count(), 3)

    def test_owner_cannot_start_conversation_with_self(self):
        with self.assertRaises(IntegrityError), transaction.atomic():
            Conversation.objects.create(item=self.item, owner=self.owner, initiator=self.owner)

    def test_sender_cannot_be_recipient(self):
        with self.assertRaises(IntegrityError), transaction.atomic():
            self.thread.messages.create(sender=self.owner, recipient=self.owner, body="你好")

    def test_messages_start_unread_and_review_does_not_mark_them_read(self):
        first = self.thread.messages.create(
            sender=self.initiator, recipient=self.owner, body="可以借吗？"
        )
        reply = self.thread.messages.create(
            sender=self.owner, recipient=self.initiator, body="可以"
        )
        reviewer = get_user_model().objects.create_user(username="reviewer", is_staff=True)
        access = ConversationAccess.objects.create(conversation=self.thread, reviewer=reviewer)
        self.assertIsNotNone(access.viewed_at)
        self.assertEqual(list(self.thread.messages.all()), [first, reply])
        self.assertEqual(Message.objects.filter(read_at__isnull=True).count(), 2)

    def test_conversation_protects_item_and_participants(self):
        for obj in (self.item, self.owner, self.initiator):
            with self.subTest(obj=obj), self.assertRaises(ProtectedError):
                obj.delete()
