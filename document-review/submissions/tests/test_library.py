from io import BytesIO
from zipfile import ZipFile

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TransactionTestCase
from django.urls import reverse

from classroom.models import Work
from reviews.models import ReviewTask
from submissions.library import ROOT, SAMPLES
from submissions.models import DocumentVersion

from .helpers import TempStorageMixin, build_classroom


class LibraryTests(TempStorageMixin, TransactionTestCase):
    def setUp(self):
        super().setUp()
        self.env = build_classroom()
        self.upload = reverse("submissions:upload", args=[self.env.group.pk])

    def download(self, code):
        response = self.client.get(reverse("submissions:sample", args=[code]))
        self.assertTrue(response["Content-Disposition"].startswith("attachment"))
        return b"".join(response.streaming_content)

    def test_authenticated_catalog_and_archive(self):
        url = reverse("submissions:library")
        self.assertEqual(self.client.get(url).status_code, 302)
        self.assertEqual(
            self.client.get(reverse("submissions:sample", args=["all"])).status_code, 302
        )
        self.client.force_login(self.env.teacher)
        self.assertEqual(
            self.client.get(reverse("submissions:sample", args=["unknown"])).status_code, 404
        )
        page = self.client.get(url)
        with ZipFile(BytesIO(self.download("all"))) as archive:
            names = {s.filename for s in SAMPLES.values()}
            self.assertEqual(set(archive.namelist()), names | {"使用说明与预期结果.md"})
            for name in names:
                self.assertContains(page, name)
                self.assertEqual(archive.read(name), (ROOT / name).read_bytes())
        self.assertFalse(Work.objects.exists())

    def test_all_downloads_through_real_submission_and_review(self):
        self.client.force_login(self.env.student)
        for code, sample in SAMPLES.items():
            if sample.count is None:
                continue
            with self.subTest(code=code):
                file = SimpleUploadedFile(sample.filename, self.download(code))
                self.assertEqual(self.client.post(self.upload, {"file": file}).status_code, 302)
                version = DocumentVersion.objects.latest("number")
                self.assertEqual(version.original_name, sample.filename)
                self.assertEqual(version.review_task.status, "completed")
                self.assertEqual(version.review_task.issues.count(), sample.count)
                self.assertEqual(version.no_text_pages, [2] if code == "D03" else [])
                if code in {"D01", "D02"}:
                    for issue in version.review_task.issues.all():
                        self.assertIn(issue.evidence[0]["location"], sample.check)
        self.assertEqual(DocumentVersion.objects.count(), 17)

    def test_rejected_samples_do_not_lock_or_create_versions(self):
        self.client.force_login(self.env.student)
        for code, sample in SAMPLES.items():
            if sample.count is None:
                with self.subTest(code=code):
                    file = SimpleUploadedFile(sample.filename, self.download(code))
                    self.assertContains(self.client.post(self.upload, {"file": file}), sample.check)
        self.assertFalse(Work.objects.exists())
        self.assertFalse(DocumentVersion.objects.exists())
        self.assertFalse(ReviewTask.objects.exists())
        self.assertFalse(self.stored_files())
