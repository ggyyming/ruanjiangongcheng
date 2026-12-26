"""审查页面测试：读取权限、重试、决定与解决表单。

C 的公共检查在独立环境是替身（NotImplementedError），这里统一
patch 共享模块 test_console.api（视图与服务层都导入同一模块对象）。
"""

from unittest.mock import patch

from django.test import TestCase
from django.urls import reverse

from reviews.models import Decision, Issue, Resolution, ReviewTask
from reviews.services import start_review
from reviews.tests.factories import (
    make_class,
    make_student,
    make_teacher,
    make_version,
    make_work,
    texts_to_segments,
)


def grant_read():
    return patch("test_console.api.can_read", return_value=True)


def grant_review():
    return patch("test_console.api.can_review", return_value=True)


def no_audit():
    return patch("test_console.api.audit")


class ReviewViewTests(TestCase):
    def setUp(self):
        self.teacher = make_teacher()
        self.student = make_student()
        self.teaching_class = make_class(self.teacher)
        self.work = make_work(self.teaching_class)
        self.version = make_version(self.work, 1, texts_to_segments(["系统应提交文挡。"]))
        start_review(version_id=self.version.id)
        self.task = ReviewTask.objects.get(version=self.version)
        self.issue = Issue.objects.get(task=self.task, category=Issue.Category.TYPO)
        self.detail_url = reverse("reviews:detail", args=[self.version.id])
        self.client.force_login(self.teacher)

    def test_detail_requires_read_permission(self):
        with patch("test_console.api.can_read", return_value=False):
            resp = self.client.get(self.detail_url)
        self.assertEqual(resp.status_code, 404)

    def test_detail_shows_status_and_issues(self):
        with grant_read():
            resp = self.client.get(self.detail_url)
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, "已完成")
        self.assertContains(resp, "疑似错别字")
        self.assertContains(resp, "文挡")

    def test_retry_rejected_without_permission(self):
        with patch("test_console.api.can_read", return_value=False), no_audit():
            resp = self.client.post(reverse("reviews:retry", args=[self.version.id]))
        self.assertEqual(resp.status_code, 404)

    def test_retry_requires_failed_status(self):
        with grant_read(), no_audit():
            page = self.client.get(reverse("reviews:detail", args=[self.version.id]))
            self.assertContains(page, "分段阅读")
            self.assertContains(page, "系统应提交文挡。")
            resp = self.client.post(reverse("reviews:retry", args=[self.version.id]))
        self.assertEqual(resp.status_code, 302)
        self.assertEqual(resp.url, self.detail_url)
        self.task.refresh_from_db()
        self.assertEqual(self.task.status, ReviewTask.Status.COMPLETED)

    def test_decide_rejected_without_permission(self):
        with patch("test_console.api.can_review", return_value=False), no_audit():
            resp = self.client.post(
                reverse("reviews:decide", args=[self.issue.id]),
                {"decision": "confirm", "reason": "确实误写"},
            )
        self.assertEqual(resp.status_code, 403)
        self.assertEqual(Decision.objects.count(), 0)

    def test_decide_empty_reason_rejected(self):
        with grant_review(), no_audit():
            resp = self.client.post(
                reverse("reviews:decide", args=[self.issue.id]),
                {"decision": "confirm", "reason": "  "},
            )
        self.assertEqual(resp.status_code, 302)
        self.assertEqual(Decision.objects.count(), 0)
        notice = self.client.session.get("review_notice")
        self.assertEqual(notice["level"], "error")

    def test_decide_success_records_decision(self):
        with grant_review(), no_audit():
            resp = self.client.post(
                reverse("reviews:decide", args=[self.issue.id]),
                {"decision": "unverified", "reason": "需要再核对"},
            )
        self.assertEqual(resp.status_code, 302)
        self.issue.refresh_from_db()
        self.assertEqual(self.issue.latest_decision.decision, Decision.Choice.UNVERIFIED)

    def test_resolve_flow(self):
        with grant_review(), no_audit():
            self.client.post(
                reverse("reviews:decide", args=[self.issue.id]),
                {"decision": "confirm", "reason": "确实误写"},
            )
        v2 = make_version(self.work, 2)
        with grant_review(), no_audit():
            resp = self.client.post(
                reverse("reviews:resolve", args=[self.issue.id]),
                {"revision_id": v2.id, "reason": "v2 已修改措辞"},
            )
        self.assertEqual(resp.status_code, 302)
        self.issue.refresh_from_db()
        self.assertIsNotNone(self.issue.resolution)
        self.assertEqual(self.issue.resolution.revision, v2)

    def test_resolve_same_version_rejected(self):
        with grant_review(), no_audit():
            self.client.post(
                reverse("reviews:decide", args=[self.issue.id]),
                {"decision": "confirm", "reason": "确认"},
            )
            resp = self.client.post(
                reverse("reviews:resolve", args=[self.issue.id]),
                {"revision_id": self.version.id, "reason": "依据"},
            )
        self.assertEqual(resp.status_code, 302)
        self.issue.refresh_from_db()
        self.assertIsNone(self.issue.resolution)
        self.assertEqual(Resolution.objects.count(), 0)

    def test_audit_recorded_for_decide(self):
        with grant_review(), patch("test_console.api.audit") as audit:
            self.client.post(
                reverse("reviews:decide", args=[self.issue.id]),
                {"decision": "confirm", "reason": "确实误写"},
            )
        self.assertTrue(audit.called)


class RetryAfterFailureViewTests(TestCase):
    def setUp(self):
        self.teacher = make_teacher()
        self.teaching_class = make_class(self.teacher)
        self.work = make_work(self.teaching_class)
        self.version = make_version(self.work, 1, texts_to_segments(["系统应提交文挡。"]))
        self.client.force_login(self.teacher)

    def test_failed_task_can_retry_from_page(self):
        with patch("reviews.services.run_rules", side_effect=RuntimeError("崩溃")):
            start_review(version_id=self.version.id)
        self.assertEqual(
            ReviewTask.objects.get(version=self.version).status,
            ReviewTask.Status.FAILED,
        )
        with grant_read(), no_audit():
            page = self.client.get(reverse("reviews:detail", args=[self.version.id]))
            self.assertContains(page, "分段阅读")
            self.assertContains(page, "系统应提交文挡。")
            resp = self.client.post(reverse("reviews:retry", args=[self.version.id]))
        self.assertEqual(resp.status_code, 302)
        self.assertEqual(resp.url, reverse("reviews:detail", args=[self.version.id]))
        task = ReviewTask.objects.get(version=self.version)
        self.assertEqual(task.status, ReviewTask.Status.COMPLETED)
        self.assertEqual(task.runs.count(), 2)
