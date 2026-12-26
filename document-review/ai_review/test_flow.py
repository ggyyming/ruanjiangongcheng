"""Exercise the teacher workflow without sending any external requests."""

import json
import os
from unittest.mock import patch

from django.test import Client, TestCase
from django.urls import reverse

from ai_review import deepseek
from ai_review.models import Review
from classroom.models import StudyGroup, TeachingClass, User, Work
from submissions.testing import create_test_version
from test_console.models import AuditLog


class TeacherReviewTests(TestCase):
    def setUp(self):
        self.enterContext(
            patch.dict(os.environ, DEEPSEEK_REVIEW_ENABLED="1", DEEPSEEK_API_KEY="test-key")
        )
        self.real_review = deepseek.review
        self.send = self.enterContext(patch.object(deepseek, "review", return_value=("flash", [])))
        self.teacher = User.objects.create(username="teacher", role="teacher")
        course = TeachingClass.objects.create(
            teacher=self.teacher, course="测试", term="1", name="甲"
        )
        group = StudyGroup.objects.create(teaching_class=course, name="组")
        work = Work.objects.create(group=group, title="规格")
        segments = [{"index": 1, "text": "测试", "location": "第 1 行"}]
        self.version = create_test_version(work, 1, segments)
        self.url = reverse("ai_review:work", args=[work.pk])
        self.client.force_login(self.teacher)

    def confirmation(self):
        page = self.client.get(self.url)
        self.assertContains(page, "确认本次 API 费用")
        self.send.assert_not_called()
        return {"confirmation": page.context["confirmation"], "consent": "yes"}

    def test_consent_required_and_cannot_replay(self):
        form = self.confirmation()
        self.assertEqual(self.client.post(self.url, form | {"consent": ""}).status_code, 400)
        self.send.assert_not_called()
        result = self.client.post(self.url, form, follow=True)
        self.assertContains(result, "本次没有返回候选")
        self.assertContains(result, "返回标识 flash")
        self.assertEqual(self.client.post(self.url, form).status_code, 400)
        self.send.assert_called_once_with(self.version.segments, "test-key", "general")
        self.assertEqual(Review.objects.get().teacher, self.teacher)

    def test_confirmation_bound_to_version(self):
        form = self.confirmation()
        create_test_version(self.version.work, 2, self.version.segments)
        self.assertEqual(self.client.post(self.url + "?version=2", form).status_code, 400)
        self.send.assert_not_called()

    def test_denied_roles_and_impersonation(self):
        for role, status in [("student", 403), ("teacher", 404)]:
            self.client.force_login(User.objects.create(username="other-" + role, role=role))
            self.assertEqual(self.client.post(self.url).status_code, status)
        admin = User.objects.create(username="admin", role=User.Role.ADMIN)
        self.client.force_login(admin)
        with self.settings(TEST_CONSOLE_ENABLED=True, TEST_CONSOLE_ADMIN_IDS=[admin.pk]):
            self.client.post(reverse("test_console:impersonate"), {"user": self.teacher.pk})
            self.assertEqual(self.client.post(self.url).status_code, 403)
        self.assertTrue(
            AuditLog.objects.filter(
                action="ai_review", outcome="denied", real_user=admin, target_user=self.teacher
            ).exists()
        )
        self.send.assert_not_called()

    def test_disabled_or_over_limit(self):
        form = self.confirmation()
        with patch.dict(os.environ, DEEPSEEK_REVIEW_ENABLED="0"):
            self.assertEqual(self.client.post(self.url, form).status_code, 400)
        create_test_version(
            self.version.work, 2, [{"index": 1, "text": "a" * 120_001, "location": "第 1 行"}]
        )
        self.assertContains(self.client.get(self.url), "未发送")
        self.send.assert_not_called()

    def test_failure_is_preserved_and_requires_new_consent(self):
        self.send.side_effect = deepseek.ReviewError("响应异常")
        form = self.confirmation()
        page = self.client.post(self.url, form, follow=True)
        self.assertContains(page, "审查失败")
        self.assertNotContains(page, "本次没有返回候选")
        self.assertIsNone(Review.objects.get().issues)
        self.assertEqual(self.client.post(self.url, form).status_code, 400)
        self.send.assert_called_once()

    def test_post_requires_csrf(self):
        self.client = Client(enforce_csrf_checks=True)
        self.client.force_login(self.teacher)
        self.assertEqual(self.client.post(self.url, self.confirmation()).status_code, 403)
        self.send.assert_not_called()

    def test_full_flow_with_only_external_transport_replaced(self):
        self.client = Client(enforce_csrf_checks=True)
        self.client.force_login(self.teacher)
        form = self.confirmation()
        form["csrfmiddlewaretoken"] = self.client.cookies["csrftoken"].value
        issue = {
            "category": "模糊表述",
            "evidence": [{"index": 1, "quote": "测试"}],
            "reason": "核对上下文",
            "suggestion": "<b>补充条件</b>",
        }
        choice = {
            "finish_reason": "stop",
            "message": {"content": json.dumps({"issues": [issue]})},
        }
        self.send.side_effect = self.real_review
        with patch.object(deepseek, "HTTPSConnection") as connection:
            response = connection.return_value.getresponse.return_value
            response.status = 200
            response.read.return_value = json.dumps(
                {"model": "flash", "choices": [choice]}
            ).encode()
            page = self.client.post(self.url, form, follow=True)
            connection.return_value.request.assert_called_once()
        self.assertContains(page, f"/submissions/versions/{self.version.pk}/#seg-1")
        self.assertContains(page, "&lt;b&gt;补充条件&lt;/b&gt;")
        self.assertEqual(Review.objects.get().issues[0]["evidence"][0]["location"], "第 1 行")
