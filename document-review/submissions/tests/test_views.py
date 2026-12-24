from unittest.mock import patch

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.urls import reverse

from classroom.models import User, Work
from submissions.models import DocumentVersion
from submissions.parsing import MAX_FILE_SIZE
from submissions.services import submit_version
from submissions.storage import private_document_storage
from submissions.testing import create_test_version

from .helpers import (
    TempStorageMixin,
    build_classroom,
    make_pdf,
    model_can_read,
    model_can_submit,
    peer_stubs,
)


class SubmissionViewTests(TempStorageMixin, TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.env = build_classroom()

    def upload_url(self, group=None):
        return reverse("submissions:upload", args=[(group or self.env.group).pk])

    def post_upload(self, data=b"content", name="spec.txt", user=None, group=None):
        self.client.force_login(user or self.env.student)
        uploaded = SimpleUploadedFile(name, data, content_type="application/octet-stream")
        return self.client.post(self.upload_url(group), {"file": uploaded})

    def create_version(self, data=b"content", name="spec.txt"):
        with peer_stubs():
            with self.captureOnCommitCallbacks(execute=True):
                return submit_version(self.env.student, self.env.group, name, data)

    def get_download(self, version, user):
        self.client.force_login(user)
        response = self.client.get(reverse("submissions:download", args=[version.pk]))
        if response.status_code == 200:
            content = b"".join(response.streaming_content)
            response.close()
            return response, content
        return response, response.content

    def test_first_upload_redirects_and_audits_successful_version(self):
        self.client.force_login(self.env.student)
        with peer_stubs(can_submit=model_can_submit) as calls:
            form = self.client.get(self.upload_url())
        self.assertEqual(form.status_code, 200)
        self.assertContains(form, "20 MiB")
        self.assertContains(form, "首次有效提交")

        with peer_stubs(can_submit=model_can_submit) as calls:
            with self.captureOnCommitCallbacks(execute=True):
                response = self.post_upload(b"title\n\nbody")

        version = DocumentVersion.objects.get()
        self.assertRedirects(
            response,
            reverse("submissions:detail", args=[version.pk]),
            fetch_redirect_response=False,
        )
        self.assertEqual(Work.objects.get().title, "spec")
        self.assertEqual(calls["reviews"], [version.pk])
        self.assertEqual(
            calls["audit"],
            [
                {
                    "request": calls["audit"][0]["request"],
                    "action": "upload",
                    "object_type": "version",
                    "object_id": version.pk,
                    "outcome": "success",
                }
            ],
        )

    def test_missing_invalid_and_oversized_uploads_audit_invalid_without_work(self):
        self.client.force_login(self.env.student)
        with peer_stubs(can_submit=model_can_submit) as calls:
            response = self.client.post(self.upload_url(), {})
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "选择一个文件")
        self.assertEqual(calls["audit"][-1]["outcome"], "invalid")
        self.assertEqual(calls["audit"][-1]["object_type"], "group")
        self.assertFalse(Work.objects.exists())

        with peer_stubs(can_submit=model_can_submit) as calls:
            response = self.post_upload(b"bad\x00text")
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "空字节")
        self.assertEqual(calls["audit"][-1]["outcome"], "invalid")
        self.assertEqual(calls["reviews"], [])
        self.assertFalse(Work.objects.exists())

        oversized = b"a" * (MAX_FILE_SIZE + 1)
        with peer_stubs(can_submit=model_can_submit) as calls:
            response = self.post_upload(oversized, "big.txt")
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "20 MiB")
        self.assertEqual(calls["audit"][-1]["outcome"], "invalid")
        self.assertEqual(calls["reviews"], [])
        self.assertFalse(Work.objects.exists())
        self.assertEqual(self.stored_files(), [])

    def test_invalid_revision_keeps_previous_version_and_file(self):
        with peer_stubs(can_submit=model_can_submit):
            with self.captureOnCommitCallbacks(execute=True):
                first = self.post_upload(b"first content")
        version = DocumentVersion.objects.get()
        self.assertEqual(first.status_code, 302)
        with peer_stubs(can_submit=model_can_submit) as calls:
            response = self.post_upload(b"   ", "revision.txt")
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "可读正文")
        self.assertEqual(
            list(
                DocumentVersion.objects.filter(work__group=self.env.group).values_list(
                    "pk", flat=True
                )
            ),
            [version.pk],
        )
        self.assertEqual(calls["audit"][-1]["outcome"], "invalid")
        self.assertEqual(calls["reviews"], [])
        self.assertEqual(len(self.stored_files()), 1)
        with version.original.storage.open(version.original.name, "rb") as original:
            self.assertEqual(original.read(), b"first content")

    def test_upload_storage_failure_audits_failed_and_leaves_nothing(self):
        with peer_stubs(can_submit=model_can_submit) as calls:
            with patch.object(private_document_storage, "save", side_effect=OSError("disk full")):
                with self.assertRaises(OSError):
                    self.post_upload()
        self.assertEqual(calls["audit"][-1]["outcome"], "failed")
        self.assertEqual(calls["audit"][-1]["object_type"], "group")
        self.assertFalse(Work.objects.exists())
        self.assertEqual(self.stored_files(), [])
        self.assertEqual(calls["reviews"], [])

    def test_review_start_failure_still_returns_detail_redirect(self):
        def fail_review(version_id):
            raise RuntimeError("review unavailable")

        with self.assertLogs("submissions.services", level="ERROR"):
            with peer_stubs(can_submit=model_can_submit, start_review=fail_review) as calls:
                with self.captureOnCommitCallbacks(execute=True):
                    response = self.post_upload(b"saved even if review fails")
        version = DocumentVersion.objects.get()
        self.assertRedirects(
            response,
            reverse("submissions:detail", args=[version.pk]),
            fetch_redirect_response=False,
        )
        self.assertEqual(calls["reviews"], [version.pk])
        self.assertEqual(len(self.stored_files()), 1)
        with peer_stubs(
            can_read=model_can_read,
            can_submit=model_can_submit,
            review_status="failed",
        ):
            detail = self.client.get(reverse("submissions:detail", args=[version.pk]))
        self.assertEqual(detail.status_code, 200)
        self.assertContains(detail, "saved even if review fails")
        self.assertContains(detail, "执行失败")

    def test_multiple_files_in_one_upload_are_rejected(self):
        self.client.force_login(self.env.student)
        uploads = [
            SimpleUploadedFile("one.txt", b"one"),
            SimpleUploadedFile("two.txt", b"two"),
        ]
        with peer_stubs(can_submit=model_can_submit) as calls:
            response = self.client.post(self.upload_url(), {"file": uploads})
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "选择一个文件")
        self.assertEqual(calls["audit"][-1]["outcome"], "invalid")
        self.assertFalse(Work.objects.exists())
        self.assertEqual(self.stored_files(), [])

    def test_history_detail_and_download_links_respect_roles(self):
        versions = [
            self.create_version(payload, name)
            for payload, name in [(b"one", "first.txt"), (b"two", "second.md")]
        ]
        detail_url = reverse("submissions:detail", args=[versions[-1].pk])
        history_url = reverse("submissions:history", args=[self.env.group.work.pk])
        upload_url = self.upload_url()

        self.client.force_login(self.env.student)
        with peer_stubs(
            can_read=model_can_read, can_submit=model_can_submit, review_status="failed"
        ) as calls:
            history = self.client.get(history_url)
            detail = self.client.get(detail_url)
        self.assertEqual(history.status_code, 200)
        self.assertContains(history, "第 2 版")
        self.assertContains(history, "second.md")
        self.assertContains(history, "执行失败")
        self.assertContains(history, upload_url)
        self.assertContains(history, reverse("reviews:detail", args=[versions[0].pk]))
        self.assertEqual(detail.status_code, 200)
        self.assertContains(detail, 'id="seg-1"')
        self.assertContains(detail, "第 1 行")
        self.assertContains(detail, "two")
        self.assertContains(detail, "执行失败")
        self.assertContains(detail, reverse("reviews:detail", args=[versions[-1].pk]))
        self.assertContains(detail, upload_url)
        self.assertEqual([entry["outcome"] for entry in calls["audit"]], ["success", "success"])

        self.client.force_login(self.env.teacher)
        with peer_stubs(can_read=model_can_read):
            teacher_history = self.client.get(history_url)
            teacher_detail = self.client.get(detail_url)
        self.assertEqual(teacher_history.status_code, 200)
        self.assertNotContains(teacher_history, upload_url)
        self.assertEqual(teacher_detail.status_code, 200)
        self.assertNotContains(teacher_detail, upload_url)
        self.assertContains(teacher_detail, "two")

    def test_pdf_detail_lists_no_text_pages_image_notice_and_failed_status(self):
        data = make_pdf([["Readable page"], []])
        with peer_stubs(can_submit=model_can_submit):
            with self.captureOnCommitCallbacks(execute=True):
                self.post_upload(data, "mixed.pdf")
        version = DocumentVersion.objects.get()
        self.client.force_login(self.env.student)
        with peer_stubs(
            can_read=model_can_read,
            can_submit=model_can_submit,
            review_status="failed",
        ):
            response = self.client.get(reverse("submissions:detail", args=[version.pk]))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "第 1 页第 1 行")
        self.assertContains(response, "无文本页：第 2 页")
        self.assertContains(response, "图片内容不做 OCR、未审查")
        self.assertContains(response, "执行失败")

    def test_review_status_failure_does_not_hide_original_text(self):
        version = self.create_version(b"still readable")

        def unavailable(version_id):
            raise RuntimeError("status unavailable")

        self.client.force_login(self.env.student)
        with self.assertLogs("submissions.views", level="WARNING"):
            with peer_stubs(
                can_read=model_can_read, can_submit=model_can_submit, review_status=unavailable
            ) as calls:
                detail = self.client.get(reverse("submissions:detail", args=[version.pk]))
                history = self.client.get(
                    reverse("submissions:history", args=[self.env.group.work.pk])
                )
        self.assertEqual(detail.status_code, 200)
        self.assertContains(detail, "still readable")
        self.assertContains(detail, "审查状态暂不可用")
        self.assertContains(detail, reverse("reviews:detail", args=[version.pk]))
        self.assertEqual(history.status_code, 200)
        self.assertContains(history, "审查状态暂不可用")
        self.assertEqual([entry["outcome"] for entry in calls["audit"]], ["success", "success"])

    def test_group_members_teachers_and_downloaded_bytes_for_every_version(self):
        payloads = [b"same bytes", b"same bytes", b"third bytes"]
        versions = [
            self.create_version(payload, f"version-{index}.txt")
            for index, payload in enumerate(payloads, start=1)
        ]
        for version, payload in zip(versions, payloads, strict=True):
            for user in (self.env.student, self.env.teacher):
                with self.subTest(version=version.number, user=user.username):
                    with peer_stubs(can_read=model_can_read) as calls:
                        response, content = self.get_download(version, user)
                    self.assertEqual(response.status_code, 200)
                    self.assertEqual(content, payload)
                    self.assertEqual(response["Content-Type"], "application/octet-stream")
                    self.assertIn("attachment", response["Content-Disposition"])
                    self.assertEqual(calls["audit"][-1]["action"], "download")
                    self.assertEqual(calls["audit"][-1]["outcome"], "success")

    def test_other_groups_ungrouped_and_foreign_teachers_cannot_read_or_download(self):
        version = self.create_version(b"private bytes")
        work = version.work
        unauthorized = [
            self.env.other_group_student,
            self.env.waiting_student,
            self.env.other_teacher,
            self.env.foreign_student,
        ]
        for user in unauthorized:
            with self.subTest(user=user.username):
                self.client.force_login(user)
                with peer_stubs(can_read=model_can_read) as calls:
                    history = self.client.get(reverse("submissions:history", args=[work.pk]))
                    detail = self.client.get(reverse("submissions:detail", args=[version.pk]))
                    download, body = self.get_download(version, user)
                self.assertEqual(history.status_code, 404)
                self.assertEqual(detail.status_code, 404)
                self.assertEqual(download.status_code, 404)
                self.assertNotIn(b"private bytes", body)
                self.assertEqual(
                    [(entry["action"], entry["outcome"]) for entry in calls["audit"]],
                    [
                        ("history", "denied"),
                        ("read", "denied"),
                        ("download", "denied"),
                    ],
                )

    def test_unauthenticated_requests_redirect_and_teachers_cannot_upload(self):
        version = self.create_version(b"content")
        self.client.logout()
        for url in (
            self.upload_url(),
            reverse("submissions:history", args=[version.work_id]),
            reverse("submissions:detail", args=[version.pk]),
            reverse("submissions:download", args=[version.pk]),
        ):
            with self.subTest(url=url):
                response = self.client.get(url)
                self.assertEqual(response.status_code, 302)
                self.assertTrue(response.url.startswith(reverse("login")))

        self.client.force_login(self.env.teacher)
        for method in (self.client.get, self.client.post):
            with (
                self.subTest(method=method.__name__),
                peer_stubs(can_submit=model_can_submit) as calls,
            ):
                response = method(self.upload_url())
                self.assertEqual(response.status_code, 403)
                self.assertEqual(calls["audit"][-1]["outcome"], "denied")

    def test_nonmember_and_unknown_role_are_denied_with_audit(self):
        version = self.create_version(b"content")
        self.client.force_login(self.env.waiting_student)
        with peer_stubs(can_submit=model_can_submit) as calls:
            response = self.post_upload(user=self.env.waiting_student)
        self.assertEqual(response.status_code, 404)
        self.assertEqual(calls["audit"][-1]["outcome"], "denied")
        self.assertEqual(Work.objects.filter(group_id=self.env.group.pk).count(), 1)

        roleless = User.objects.create_user("roleless", role="")
        self.client.force_login(roleless)
        with peer_stubs(can_read=model_can_read) as calls:
            response = self.client.get(reverse("submissions:detail", args=[version.pk]))
        self.assertEqual(response.status_code, 403)
        self.assertEqual(calls["audit"][-1]["outcome"], "denied")

    def test_missing_original_returns_404_and_audits_failed_but_detail_works(self):
        work = Work.objects.create(group=self.env.group, title="S1 作品")
        version = create_test_version(
            work, 1, [{"index": 1, "location": "第 1 行", "text": "测试工厂片段"}]
        )
        self.client.force_login(self.env.student)
        with peer_stubs(can_read=model_can_read) as calls:
            download, body = self.get_download(version, self.env.student)
            detail = self.client.get(reverse("submissions:detail", args=[version.pk]))
        self.assertEqual(download.status_code, 404)
        self.assertNotIn("测试工厂片段".encode(), body)
        download_audit = next(entry for entry in calls["audit"] if entry["action"] == "download")
        self.assertEqual(download_audit["outcome"], "failed")
        self.assertEqual(detail.status_code, 200)
        self.assertContains(detail, "测试工厂片段")

    def test_s1_work_without_versions_has_empty_history(self):
        work = Work.objects.create(group=self.env.group, title="S1 作品")
        self.client.force_login(self.env.student)
        with peer_stubs(can_read=model_can_read, can_submit=model_can_submit) as calls:
            response = self.client.get(reverse("submissions:history", args=[work.pk]))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "本组尚未提交版本")
        self.assertEqual(calls["audit"][-1]["outcome"], "success")
