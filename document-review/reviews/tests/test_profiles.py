from unittest.mock import patch

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.urls import reverse

from classroom.models import User, Work
from reviews.models import Decision, Issue, Standard
from reviews.profiles import profile
from reviews.services import review_summary, start_review
from submissions.tests.helpers import TempStorageMixin, build_classroom

from .factories import make_version, texts_to_segments


class StandardFlow(TempStorageMixin, TestCase):
    def setUp(self):
        super().setUp()
        self.env = build_classroom()
        self.url = reverse("reviews:standards")
        self.upload = reverse("submissions:upload", args=[self.env.group.pk])
        self.form = {"name": "验收说明", "sections": "验证结果\n操作步骤"}
        self.client.force_login(self.env.teacher)

    def test_public_and_private(self):
        self.client.post(self.url, self.form)
        self.client.post(self.url, self.form | {"course": self.env.other_class.pk})
        self.assertFalse(Standard.objects.exists())
        self.client.post(self.url, self.form | {"course": self.env.teaching_class.pk})
        item = Standard.objects.get()
        self.client.force_login(self.env.other_teacher)
        self.assertEqual(self.client.post(self.url, {"retire": item.pk}).status_code, 404)
        self.client.force_login(self.env.student)
        self.assertEqual(self.client.post(self.url, self.form).status_code, 403)
        self.assertNotContains(self.client.get(self.upload), 'name="standard"')
        admin = User.objects.create(username="root", role="admin")
        self.client.force_login(admin)
        with self.settings(TEST_CONSOLE_ENABLED=True, TEST_CONSOLE_ADMIN_IDS=[admin.pk]):
            self.client.post(self.url, self.form)
            self.assertTrue(Standard.objects.filter(course=None, author=admin).exists())
            self.client.post(reverse("test_console:impersonate"), {"user": self.env.teacher.pk})
            self.assertEqual(self.client.post(self.url, self.form).status_code, 403)

    def test_import_only_previews(self):
        page = self.client.post(
            self.url,
            {"import": "", "source": SimpleUploadedFile("x.md", "## 1. 取样过程\n原文".encode())},
        )
        self.assertContains(page, "取样过程")
        self.assertFalse(Standard.objects.exists())

    def test_scope_and_frozen_sections(self):
        other = Standard.objects.create(
            author=self.env.other_teacher,
            course=self.env.other_class,
            name="他班",
            sections=["材料"],
        )

        def assign(course, key):
            return self.client.post(self.url, {"default_course": course.pk, "standard": key})

        course = self.env.teaching_class
        self.assertEqual(assign(course, f"custom-{other.pk}").status_code, 403)
        self.assertEqual(assign(self.env.other_class, "general").status_code, 404)
        item = Standard.objects.create(
            author=self.env.teacher, course=course, name="本班", sections=["范围"]
        )
        self.assertEqual(assign(course, f"custom-{item.pk}").status_code, 302)
        self.client.force_login(self.env.student)

        def upload(**kwargs):
            return self.client.post(
                self.upload, {"file": SimpleUploadedFile("a.md", b"hello"), **kwargs}
            )

        for key in ("general", f"custom-{other.pk}", f"custom-{item.pk}"):
            self.assertContains(upload(standard=key), "模板由负责教师设置")
        self.assertFalse(Work.objects.exists())
        with self.captureOnCommitCallbacks(execute=True):
            self.assertEqual(upload().status_code, 302)
        self.client.force_login(self.env.teacher)
        self.client.post(self.url, {"retire": item.pk})
        self.assertEqual(profile(course)["key"], "general")
        self.assertEqual(Issue.objects.get().task.profile["sections"], ["范围"])

    def test_publish_as_default(self):
        course = self.env.teaching_class
        self.client.post(self.url, self.form | {"course": course.pk, "make_default": "on"})
        self.assertEqual(profile(course)["sections"], ["验证结果", "操作步骤"])
        self.assertEqual(profile(self.env.other_class)["key"], "general")

    def test_public_template_default(self):
        item = Standard.objects.create(author=self.env.teacher, name="公共", sections=["记录"])
        course = self.env.teaching_class
        response = self.client.post(
            self.url, {"default_course": course.pk, "standard": f"custom-{item.pk}"}, follow=True
        )
        self.assertContains(response, "公共 · 公共")
        self.assertEqual(profile(course)["sections"], ["记录"])
        self.client.post(self.url, {"default_course": course.pk, "standard": "general"})
        self.assertEqual(profile(course)["sections"], [])

    def test_no_external_endpoint(self):
        self.assertEqual(self.client.get("/ai-review/works/1/").status_code, 404)
        self.assertEqual(self.client.post("/ai-review/works/1/").status_code, 404)

    def test_archive_and_decision_lock(self):
        item = Standard.objects.create(
            author=self.env.teacher,
            course=self.env.teaching_class,
            name="自定",
            sections=["架构设计", "需求"],
        )
        key = f"custom-{item.pk}"
        v = make_version(
            Work.objects.create(group=self.env.group, title="示例"),
            1,
            texts_to_segments(["请提交文挡"]),
        )
        start_review(v.pk)
        old = Issue.objects.get()
        url = reverse("reviews:change_standard", args=[v.pk])
        self.client.force_login(self.env.student)
        self.assertEqual(self.client.post(url, {"standard": key}).status_code, 403)
        self.client.force_login(self.env.teacher)
        with patch("reviews.services.run_rules", side_effect=RuntimeError):
            self.assertContains(self.client.post(url, {"standard": key}, follow=True), "保留原结果")
        self.assertEqual(review_summary(v.work_id)["pending_count"], 1)
        self.assertContains(self.client.post(url, {"standard": key}, follow=True), "历史候选（1）")
        self.assertEqual(review_summary(v.work_id)["pending_count"], 2)

        def decide(i):
            self.client.post(
                reverse("reviews:decide", args=[i.pk]), {"decision": "reject", "reason": "核实"}
            )

        decide(old)
        self.assertFalse(Decision.objects.exists())
        decide(Issue.objects.filter(archived_in=None).first())
        self.assertContains(
            self.client.post(url, {"standard": "general"}, follow=True), "已有复核决定"
        )
        self.assertEqual(v.review_task.runs.count(), 2)
        report = self.client.get(reverse("reviews:detail", args=[v.pk]), {"export": "txt"})
        self.assertContains(report, "架构设计")
        self.assertContains(report, "请提交文挡")
