from unittest.mock import patch

from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import DatabaseError, connection, transaction
from django.test import TransactionTestCase
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from classroom.models import User
from classroom.services import assign_member
from reviews.models import Decision, Issue, ReviewTask
from reviews.services import review_summary
from submissions.models import DocumentVersion
from submissions.services import submit_version
from submissions.tests.helpers import TempStorageMixin, build_classroom
from submissions.tests.test_samples import CASES, SAMPLES
from test_console.middleware import IMPERSONATE_SESSION_KEY
from test_console.models import AuditLog


class WorkflowTests(TempStorageMixin, TransactionTestCase):
    """Exercise real commit callbacks, version storage, review rules and console permissions."""

    def setUp(self):
        super().setUp()
        self.env = build_classroom()
        self.admin = User.objects.create_user("admin", role=User.Role.ADMIN)
        self.client.force_login(self.env.student)
        self.upload = reverse("submissions:upload", args=[self.env.group.pk])
        self.course = reverse("class-detail", args=[self.env.teaching_class.pk])
        self.enterContext(
            self.settings(TEST_CONSOLE_ENABLED=True, TEST_CONSOLE_ADMIN_IDS=[self.admin.pk])
        )

    def submit(self, text="R-01 用户应提交文挡"):
        file = SimpleUploadedFile("demo.md", text.encode())
        response = self.client.post(self.upload, {"file": file})
        self.assertEqual(response.status_code, 302)
        return DocumentVersion.objects.latest("number")

    def test_navigation_and_revision(self):
        self.assertContains(self.client.get(self.course), self.upload)
        version = self.submit()
        work = reverse("work-detail", args=[version.work_id])
        result = reverse("reviews:detail", args=[version.pk])
        issue = Issue.objects.get(task__version=version, category="typo")
        decide = reverse("reviews:decide", args=[issue.pk])
        resolve = reverse("reviews:resolve", args=[issue.pk])
        self.assertEqual(self.client.post(decide).status_code, 403)
        self.client.force_login(self.env.teacher)
        page = self.client.get(work)
        self.assertContains(page, reverse("submissions:history", args=[version.work_id]))
        self.assertContains(page, result)
        self.assertNotContains(page, self.upload)
        for decision in ["confirm", "reject", "confirm"]:
            self.assertContains(self.client.get(result), decide)
            self.client.post(decide, {"decision": decision, "reason": "已核对"})
        self.assertEqual(issue.decisions.count(), 3)
        self.assertNotContains(self.client.get(result), resolve)
        self.client.force_login(self.env.student)
        revised = self.submit("R-01 提交。验收：显示编号")
        self.client.force_login(self.env.teacher)
        self.assertContains(self.client.get(result), resolve)
        self.client.post(resolve, {"revision_id": revised.pk, "reason": "已修改"})
        self.assertNotContains(self.client.get(result), decide)
        self.assertEqual(issue.resolution.revision_id, revised.pk)

    def test_failed_revision_keeps_history_and_retry_outcome(self):
        self.submit()
        with patch("reviews.services.run_rules", side_effect=RuntimeError("模拟失败")):
            v2 = self.submit()
            self.assertTrue(review_summary(v2.work_id)["has_history_open"])
            url = reverse("reviews:retry", args=[v2.pk])
            response = self.client.post(url, follow=True)
            self.assertNotContains(response, "本次审查没有候选问题")
            self.assertEqual(AuditLog.objects.filter(action="retry").last().outcome, "failed")
        self.client.post(url)
        self.assertEqual(v2.review_task.status, "completed")
        self.assertEqual(v2.review_task.runs.count(), 3)
        self.assertEqual(DocumentVersion.objects.count(), 2)

    def test_task_creation_and_publication_failure_are_recoverable(self):
        with patch("reviews.services.start_review", side_effect=RuntimeError("无法启动")):
            with self.assertLogs("submissions.services", level="ERROR"):
                first = self.submit()
        with patch(
            "reviews.services.run_rules", return_value=[{"category": "vague", "title": None}]
        ):
            second = self.submit()
        for version in (first, second):
            task = ReviewTask.objects.get(version=version)
            self.assertEqual(task.status, "failed")
            self.assertFalse(task.issues.exists())
            self.client.post(reverse("reviews:retry", args=[version.pk]))
            task.refresh_from_db()
            self.assertEqual(task.status, "completed")
            self.assertEqual(task.runs.count(), 2)

    def test_summary_query_count_is_bounded(self):
        version = self.submit(
            "\n".join(f"第{n}条申请必须成功。第{n}条申请必须拒绝。" for n in range(100))
        )
        with CaptureQueriesContext(connection) as queries:
            summary = review_summary(version.work_id)
        self.assertGreaterEqual(summary["pending_count"], 100)
        self.assertEqual(len(queries), 3)

    def test_extra_file_fields_and_external_rollback(self):
        files = {k: SimpleUploadedFile("doc.txt", b"text") for k in ("file", "another")}
        self.assertContains(self.client.post(self.upload, files), "一个文件")
        with self.assertRaises(RuntimeError), transaction.atomic():
            submit_version(self.env.student, self.env.group, "doc.txt", b"text")
        self.assertFalse(self.stored_files())

    def test_console_rechecks_identity_and_recovers_real_user(self):
        self.client.force_login(self.admin)
        self.client.post(reverse("test_console:impersonate"), {"user": self.env.student.pk})
        with self.settings(TEST_CONSOLE_ENABLED=False):
            response = self.client.post(self.upload, {"file": SimpleUploadedFile("doc.txt", b"x")})
            self.assertEqual(response.status_code, 403)
            self.assertNotIn(IMPERSONATE_SESSION_KEY, self.client.session)
            self.assertEqual(self.client.get("/").wsgi_request.user.pk, self.admin.pk)
        self.assertFalse(DocumentVersion.objects.exists())

    def test_console_audit_and_locked_groups(self):
        self.client.force_login(self.admin)
        switch = reverse("test_console:impersonate")
        leave = reverse("test_console:exit")
        self.client.post(switch, {"user": self.env.student.pk})
        version = self.submit()
        self.client.get(reverse("reviews:detail", args=[version.pk]))
        self.client.post(leave)
        for member, group in [
            (self.env.member, self.env.other_group),
            (self.env.waiting, self.env.group),
        ]:
            response = self.client.post(
                reverse("test_console:assign"), {"enrollment": member.pk, "group": group.pk}
            )
            self.assertContains(response, "锁定")
        actions = AuditLog.objects.filter(
            real_user=self.admin, target_user=self.env.student
        ).values_list("action", flat=True)
        for action in ("impersonate", "upload", "results", "exit", "assign"):
            self.assertIn(action, actions)

    def test_audit_write_failure_does_not_commit_changes(self):
        with patch.object(AuditLog.objects, "create", side_effect=DatabaseError("audit")):
            response = self.client.post(
                self.upload, {"file": SimpleUploadedFile("demo.md", b"text")}
            )
            self.assertEqual(response.status_code, 503)
        self.assertFalse(DocumentVersion.objects.exists())
        self.assertFalse(self.stored_files())
        version = self.submit()
        self.client.force_login(self.env.teacher)
        issue = version.review_task.issues.first()
        with patch.object(AuditLog.objects, "create", side_effect=DatabaseError("audit")):
            response = self.client.post(
                reverse("reviews:decide", args=[issue.pk]), {"decision": "reject", "reason": "反馈"}
            )
            self.assertEqual(response.status_code, 503)
        self.assertFalse(Decision.objects.exists())

    def test_assignment_before_upload_and_stale_enrollment(self):
        env = self.env
        self.assertIsNone(assign_member(env.member, env.other_group))
        self.assertEqual(
            self.client.post(self.upload, {"file": SimpleUploadedFile("x.txt", b"x")}).status_code,
            404,
        )
        self.upload = reverse("submissions:upload", args=[env.other_group.pk])
        self.submit()
        self.assertIn("锁定", assign_member(env.member, env.group))
        env.member.refresh_from_db()
        self.assertEqual(env.member.group, env.other_group)

    def test_samples_download_and_scope(self):
        for number, name in enumerate(CASES, 1):
            data = (SAMPLES / name).read_bytes()
            self.client.force_login(self.env.student)
            response = self.client.post(self.upload, {"file": SimpleUploadedFile(name, data)})
            self.assertEqual(response.status_code, 302)
            version = DocumentVersion.objects.get(number=number)
            self.assertEqual(version.review_task.status, "completed")
            download = reverse("submissions:download", args=[version.pk])
            for allowed in [self.env.teammate, self.env.teacher]:
                self.client.force_login(allowed)
                response = self.client.get(download)
                self.assertEqual(b"".join(response.streaming_content), data)
                response.close()
        result = reverse("reviews:detail", args=[version.pk])
        for other in [
            self.env.other_group_student,
            self.env.waiting_student,
            self.env.foreign_student,
            self.env.other_teacher,
        ]:
            self.client.force_login(other)
            self.assertEqual(self.client.get(download).status_code, 404)
            self.assertEqual(self.client.get(result).status_code, 404)
        self.client.logout()
        self.assertRedirects(self.client.get(result), reverse("login") + "?next=" + result)

    def test_bad_revision_is_audited(self):
        version = self.submit()
        issue = version.review_task.issues.first()
        self.client.force_login(self.env.teacher)
        self.client.post(
            reverse("reviews:decide", args=[issue.pk]), {"decision": "confirm", "reason": "已核对"}
        )
        for value in ("", "abc", "9" * 100):
            response = self.client.post(
                reverse("reviews:resolve", args=[issue.pk]),
                {"reason": "修订", "revision_id": value},
                follow=True,
            )
            self.assertContains(response, "请选择有效的文档版本")
            self.assertEqual(AuditLog.objects.filter(action="resolve").last().outcome, "invalid")
        self.assertIsNone(issue.resolution)

    def test_impersonated_upload_audit_outage(self):
        self.client.force_login(self.admin)
        self.client.post(reverse("test_console:impersonate"), {"user": self.env.student.pk})
        with patch.object(AuditLog.objects, "create", side_effect=DatabaseError("audit")):
            response = self.client.post(
                self.upload, {"file": SimpleUploadedFile("demo.md", b"text")}
            )
            self.assertEqual(response.status_code, 503)
        self.assertFalse(DocumentVersion.objects.exists())
        self.assertFalse(self.stored_files())

    def test_text_gap_keeps_evidence_indices(self):
        version = self.submit("标题\n\n\n尽快实现")
        page = self.client.get(reverse("submissions:detail", args=[version.pk]))
        self.assertContains(page, "空白 2 行")
        self.assertContains(page, 'id="seg-2"')
        self.assertContains(page, "第 4 行")
