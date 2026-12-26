from unittest.mock import patch

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import SimpleTestCase, TestCase
from django.urls import reverse

from classroom.models import User, Work
from reviews.models import Decision, Issue, Standard
from reviews.profiles import profile
from reviews.rules import run_rules
from reviews.services import review_summary, start_review
from submissions.tests.helpers import TempStorageMixin, build_classroom

from .factories import make_version, texts_to_segments


class ProfileChecks(SimpleTestCase):
    def inspect(self, lines):
        segments = texts_to_segments(lines)
        spec = profile(segments)
        return spec["key"], run_rules(segments, spec)

    def test_report_citations_are_not_requirements(self):
        key, issues = self.inspect(
            [
                "# 双主题 AI 智能体使用验证报告",
                "## B.1 基本信息与工具使用",
                "- 小组编号：",
                "- 成员名单：",
                "## B.2 关键任务与人机交互记录",
                "引用 DR-R-01，DR-R-08 已撤销，教师与老师。",
                "## B.3 智能体任务约束与执行记录",
                "若未布置，填写“不适用”。",
                "## B.4 证据索引",
                "E-01 摘录",
            ]
        )
        self.assertEqual(key, "ai")
        self.assertEqual([i["title"] for i in issues], ["基本信息未填写"])
        self.assertEqual(len(issues[0]["evidence"]), 2)
        self.assertTrue(issues[0]["suggestion"])

    def test_general_and_conflict(self):
        key, issues = self.inspect(
            [
                "# 交接清单",
                "参见需求规格说明书。",
                "第三条申请必须拒绝。",
                "第三条必须成功。",
                "尽快",
                "尽快",
            ]
        )
        self.assertEqual(key, "general")
        self.assertEqual([i["category"] for i in issues], ["conflict", "vague"])
        self.assertEqual([len(i["evidence"]) for i in issues], [2, 2])

    def test_sections_and_table_mapping(self):
        for name, key in [
            ("需求分析质量验证报告", "quality"),
            ("软件设计说明书", "design"),
            ("测试报告", "test"),
            ("项目总结报告", "summary"),
        ]:
            self.assertEqual(self.inspect([name])[0], key)
        key, issues = self.inspect(
            [
                "# 需求规格说明书",
                "### 3.2 性能",
                "时间限制",
                "| TPL-06 质量 | 3.2 |",
                "| TPL-07 验收 | 3.20 |",
                "DR-R-01 已撤销",
                "引用 DR-R-02",
            ]
        )
        self.assertEqual(key, "srs")
        self.assertNotIn("TPL-06", [i["template_ref"] for i in issues])
        self.assertIn("TPL-07", [i["template_ref"] for i in issues])
        self.assertFalse(any(i["category"] == "acceptance" for i in issues))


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
        self.assertContains(self.client.get(self.upload), "本班 · 验收说明")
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
        item = Standard.objects.create(
            author=self.env.other_teacher,
            course=self.env.other_class,
            name="他班",
            sections=["材料"],
        )
        self.client.force_login(self.env.student)

        def upload():
            return self.client.post(
                self.upload,
                {"file": SimpleUploadedFile("a.md", b"hello"), "standard": f"custom-{item.pk}"},
            )

        self.assertContains(upload(), "不可用")
        self.assertFalse(Work.objects.exists())
        item = Standard.objects.create(
            author=self.env.teacher, course=self.env.teaching_class, name="本班", sections=["范围"]
        )
        with self.captureOnCommitCallbacks(execute=True):
            self.assertEqual(upload().status_code, 302)
        self.client.force_login(self.env.teacher)
        self.client.post(self.url, {"retire": item.pk})
        self.client.force_login(self.env.student)
        self.assertContains(upload(), "不可用")
        self.assertEqual(Issue.objects.get().task.profile["sections"], ["范围"])

    def test_archive_and_decision_lock(self):
        v = make_version(
            Work.objects.create(group=self.env.group, title="示例"),
            1,
            texts_to_segments(["尽快提交"]),
        )
        start_review(v.pk)
        old = Issue.objects.get()
        url = reverse("reviews:change_standard", args=[v.pk])
        self.client.force_login(self.env.student)
        self.assertEqual(self.client.post(url, {"standard": "design"}).status_code, 403)
        self.client.force_login(self.env.teacher)
        with patch("reviews.services.run_rules", side_effect=RuntimeError):
            self.assertContains(
                self.client.post(url, {"standard": "design"}, follow=True), "保留原结果"
            )
        self.assertEqual(review_summary(v.work_id)["pending_count"], 1)
        self.assertContains(
            self.client.post(url, {"standard": "design"}, follow=True), "历史候选（1）"
        )
        self.assertEqual(review_summary(v.work_id)["pending_count"], 4)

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
        self.assertNotContains(report, "尽快提交")
