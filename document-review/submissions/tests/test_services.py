from unittest.mock import patch

from django.db import DatabaseError, IntegrityError, transaction
from django.test import TestCase
from django.urls import reverse

from classroom.models import Enrollment, Work
from submissions import parsing
from submissions.models import DocumentVersion
from submissions.parsing import InvalidSubmission
from submissions.services import SubmissionNotAllowed, submit_version
from submissions.storage import private_document_storage
from submissions.testing import create_test_version

from .helpers import TempStorageMixin, build_classroom, peer_stubs


class SubmissionServiceTests(TempStorageMixin, TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.env = build_classroom()

    def submit(self, data=b"first line\nsecond line", name="spec.txt", user=None, group=None):
        return submit_version(user or self.env.student, group or self.env.group, name, data)

    def test_first_valid_submission_creates_work_v1_file_and_triggers_review_once(self):
        with peer_stubs() as calls:
            with self.captureOnCommitCallbacks(execute=True):
                version = self.submit()

        work = Work.objects.get(group=self.env.group)
        self.assertEqual(work.title, "spec")
        self.assertEqual(version.work_id, work.pk)
        self.assertEqual(version.number, 1)
        self.assertEqual(version.submitted_by, self.env.student)
        self.assertEqual(version.encoding, "utf-8")
        self.assertEqual(calls["reviews"], [version.pk])
        self.assertEqual(len(self.stored_files()), 1)
        with version.original.storage.open(version.original.name, "rb") as original:
            self.assertEqual(original.read(), b"first line\nsecond line")

    def test_existing_s1_work_receives_v1_without_duplicate_work(self):
        work = Work.objects.create(group=self.env.group, title="S1 预置作品")
        with peer_stubs():
            with self.captureOnCommitCallbacks(execute=True):
                version = self.submit()
        self.assertEqual(version.work_id, work.pk)
        self.assertEqual(version.number, 1)
        self.assertEqual(Work.objects.filter(group=self.env.group).count(), 1)
        self.assertEqual(Work.objects.get(pk=work.pk).title, "S1 预置作品")

    def test_versions_increment_keep_duplicate_content_and_never_change_work(self):
        payloads = [b"same", b"same", b"different"]
        with peer_stubs() as calls:
            with self.captureOnCommitCallbacks(execute=True):
                versions = [
                    self.submit(payloads[index], name=name)
                    for index, name in enumerate(["first.txt", "later.md", "third.txt"])
                ]

        self.assertEqual([version.number for version in versions], [1, 2, 3])
        self.assertEqual(Work.objects.filter(group=self.env.group).count(), 1)
        work = Work.objects.get(group=self.env.group)
        self.assertEqual(work.title, "first")
        self.assertEqual(calls["reviews"], [version.pk for version in versions])
        names = {version.original.name for version in versions}
        self.assertEqual(len(names), 3)
        for version, payload in zip(versions, payloads, strict=True):
            with version.original.storage.open(version.original.name, "rb") as original:
                self.assertEqual(original.read(), payload)
        self.assertEqual(len(self.stored_files()), 3)

    def test_invalid_first_and_revision_leave_no_partial_data(self):
        with peer_stubs() as calls:
            with self.assertRaisesRegex(InvalidSubmission, "空字节"):
                self.submit(b"bad\x00text")
        self.assertFalse(Work.objects.filter(group=self.env.group).exists())
        self.assertEqual(self.stored_files(), [])
        self.assertEqual(calls["reviews"], [])

        with peer_stubs():
            with self.captureOnCommitCallbacks(execute=True):
                version = self.submit(b"valid version")
        first_file = version.original.name
        with peer_stubs() as calls:
            with self.assertRaisesRegex(InvalidSubmission, "可读正文"):
                self.submit(b" \n\t")
        self.assertEqual(
            list(
                DocumentVersion.objects.filter(work__group=self.env.group).values_list(
                    "pk", flat=True
                )
            ),
            [version.pk],
        )
        self.assertEqual(len(self.stored_files()), 1)
        self.assertEqual(calls["reviews"], [])
        with version.original.storage.open(first_file, "rb") as original:
            self.assertEqual(original.read(), b"valid version")

    def test_invalid_first_submission_does_not_lock_the_group(self):
        with peer_stubs():
            with self.assertRaises(InvalidSubmission):
                self.submit(b"")
        self.assertFalse(Work.objects.filter(group=self.env.group).exists())

        self.client.force_login(self.env.teacher)
        assign = reverse("group-assign", args=[self.env.teaching_class.pk, self.env.waiting.pk])
        response = self.client.post(assign, {"group": self.env.group.pk})
        self.assertEqual(response.status_code, 302)
        self.env.waiting.refresh_from_db()
        self.assertEqual(self.env.waiting.group_id, self.env.group.pk)

    def test_membership_is_rechecked_inside_transaction_after_parsing(self):
        real_parse = parsing.parse_document

        def move_student_during_parse(raw_name, data):
            parsed = real_parse(raw_name, data)
            Enrollment.objects.filter(pk=self.env.member.pk).update(
                group_id=self.env.other_group.pk
            )
            return parsed

        with (
            patch("submissions.services.parse_document", side_effect=move_student_during_parse),
            peer_stubs(can_submit=True) as calls,
        ):
            with self.assertRaises(SubmissionNotAllowed):
                self.submit()
        self.assertFalse(Work.objects.filter(group=self.env.group).exists())
        self.assertEqual(self.stored_files(), [])
        self.assertEqual(calls["reviews"], [])

    def test_permission_false_before_write_creates_nothing(self):
        with peer_stubs(can_submit=False) as calls:
            with self.assertRaises(SubmissionNotAllowed):
                self.submit()
        self.assertFalse(Work.objects.filter(group=self.env.group).exists())
        self.assertEqual(self.stored_files(), [])
        self.assertEqual(calls["reviews"], [])

    def test_file_write_failure_rolls_back_work_and_reports_no_file(self):
        with peer_stubs() as calls:
            with patch.object(private_document_storage, "save", side_effect=OSError("disk full")):
                with self.assertRaises(OSError):
                    self.submit()
        self.assertFalse(Work.objects.filter(group=self.env.group).exists())
        self.assertEqual(DocumentVersion.objects.count(), 0)
        self.assertEqual(self.stored_files(), [])
        self.assertEqual(calls["reviews"], [])

    def test_version_save_failure_removes_saved_file_and_rolls_back_work(self):
        with peer_stubs() as calls:
            with patch.object(DocumentVersion, "save", side_effect=DatabaseError("db down")):
                with self.assertRaises(DatabaseError):
                    self.submit()
        self.assertFalse(Work.objects.filter(group=self.env.group).exists())
        self.assertEqual(DocumentVersion.objects.count(), 0)
        self.assertEqual(self.stored_files(), [])
        self.assertEqual(calls["reviews"], [])

    def test_review_start_failure_still_keeps_committed_version_and_file(self):
        def fail_review(version_id):
            raise RuntimeError("review unavailable")

        with self.assertLogs("submissions.services", level="ERROR"):
            with peer_stubs(start_review=fail_review) as calls:
                with self.captureOnCommitCallbacks(execute=True):
                    version = self.submit()
        self.assertTrue(DocumentVersion.objects.filter(pk=version.pk).exists())
        self.assertEqual(len(self.stored_files()), 1)
        self.assertEqual(calls["reviews"], [version.pk])
        with version.original.storage.open(version.original.name, "rb") as original:
            self.assertEqual(original.read(), b"first line\nsecond line")

    def test_valid_first_submission_locks_moves_and_joins(self):
        with peer_stubs():
            with self.captureOnCommitCallbacks(execute=True):
                self.submit()
        self.client.force_login(self.env.teacher)

        move_url = reverse("group-assign", args=[self.env.teaching_class.pk, self.env.member.pk])
        response = self.client.post(move_url, {"group": self.env.other_group.pk})
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "锁定")
        self.env.member.refresh_from_db()
        self.assertEqual(self.env.member.group_id, self.env.group.pk)

        add_url = reverse("group-assign", args=[self.env.teaching_class.pk, self.env.waiting.pk])
        response = self.client.post(add_url, {"group": self.env.group.pk})
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "锁定")
        self.env.waiting.refresh_from_db()
        self.assertIsNone(self.env.waiting.group_id)

    def test_create_test_version_fills_required_fields_without_review(self):
        work = Work.objects.create(group=self.env.group, title="S1 作品")
        segments = [{"index": 1, "location": "第 1 行", "text": "示例"}]
        with peer_stubs() as calls:
            version = create_test_version(work, 1, segments)
        self.assertEqual(version.work_id, work.pk)
        self.assertEqual(version.number, 1)
        self.assertEqual(version.segments, segments)
        self.assertEqual(version.submitted_by, self.env.student)
        self.assertEqual(version.original_name, "test.txt")
        self.assertEqual(version.original.name, "")
        self.assertEqual(calls["reviews"], [])
        with transaction.atomic():
            with self.assertRaises(IntegrityError):
                create_test_version(work, 1, [])

    def test_private_storage_never_exposes_a_public_url(self):
        with self.assertRaises(NotImplementedError):
            private_document_storage.url("documents/example.txt")
