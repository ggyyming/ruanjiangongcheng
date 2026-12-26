"""离线阅读、错字、逻辑冲突和教师模板的回归检查。"""

from io import BytesIO

from django.test import SimpleTestCase
from docx import Document

from reviews.reading import reading_view
from reviews.rules import run_rules
from submissions.parsing import parse_document

from .factories import texts_to_segments


class ReadingTests(SimpleTestCase):
    def test_long_plain_text_and_missing_template(self):
        text = "请先完成教学任务，再根据要求提交材料。" * 20
        segments = texts_to_segments([text] + ["普通正文"] * 21)
        rows, outline = reading_view(segments, ["完全不同"])
        self.assertGreater(len(outline), 1)
        self.assertGreater(len(rows[0]["parts"]), 1)
        self.assertEqual("".join(rows[0]["parts"]), text)
        self.assertEqual([r["index"] for r in rows], list(range(1, 23)))

    def test_markdown_and_list(self):
        rows, outline = reading_view(
            texts_to_segments(
                ["# 标题", "## 段落", "- 第一项", "| 列一 | 列二 |", "|---|---|", "| 甲 | 乙 |"]
            ),
            [],
        )
        self.assertEqual(
            [r["kind"] for r in rows], ["title", "title", "point", "cells", "divider", "cells"]
        )
        self.assertEqual(rows[-1]["parts"], ["甲", "乙"])
        self.assertEqual(outline, [(1, "标题"), (2, "段落")])

    def test_docx_styles(self):
        doc = Document()
        doc.add_heading("试验过程", level=1)
        doc.add_paragraph("整理材料", style="List Bullet")
        buf = BytesIO()
        doc.save(buf)
        segments = parse_document("试验.docx", buf.getvalue()).segments
        rows, _ = reading_view(segments, [])
        self.assertEqual([r["kind"] for r in rows], ["title", "point"])
        self.assertEqual(rows[1]["location"], "第 2 段")


class OfflineRulesTests(SimpleTestCase):
    def inspect(self, *lines, sections=()):
        return run_rules(texts_to_segments(lines), {"sections": sections})

    def test_no_automatic_template(self):
        for heading in ("需求规格说明书", "软件测试报告", "项目总结报告", "AI 智能体使用验证报告"):
            self.assertEqual(
                self.inspect(
                    "# " + heading,
                    "DR-R-01 已撤销，若未布置填写“不适用”。",
                    "学生、读者、老师、教师。",
                ),
                [],
            )

    def test_spelling_grouped_and_location_retained(self):
        found = self.inspect("用户登陆后下载文挡。", "文挡已提交。")
        self.assertEqual(len(found), 2)
        issue = next(i for i in found if "文档" in i["suggestion"])
        self.assertEqual(issue["category"], "typo")
        self.assertEqual([r["location"] for r in issue["evidence"]], ["第 1 行", "第 2 行"])
        self.assertEqual(self.inspect("用户登录系统后提交文档。"), [])

    def test_logic_and_context(self):
        for a, b in [
            ("第三条必须成功。", "第三条申请必须拒绝。"),
            ("学生可以删除记录。", "学生不得删除记录。"),
            ("每人最多借两本书。", "每人至少借3本书。"),
            ("文件大小不超过20 MB。", "文件大小不超过10 MB。"),
        ]:
            with self.subTest(a=a):
                findings = self.inspect(a, b)
                self.assertEqual([f["category"] for f in findings], ["conflict"])
                self.assertEqual(len(findings[0]["evidence"]), 2)
        self.assertEqual(self.inspect("学生可以删除记录。", "教师不得删除记录。"), [])
        self.assertEqual(self.inspect("每人最多借两本书。", "每人至少借一本书。"), [])
        self.assertEqual(self.inspect("文件大小不超过20 MB。", "文件大小不超过20 MB。"), [])

    def test_limit_and_accepted_ordinal(self):
        issues = self.inspect(
            "每名学生最多可以预约两本图书。", "学生预约第三本图书时，系统应当允许预约。"
        )
        self.assertEqual([i["category"] for i in issues], ["conflict"])
        self.assertEqual(len(issues[0]["evidence"]), 2)

    def test_correct_phrases(self):
        self.assertEqual(
            self.inspect("以经核验的第三方回执为依据。", "的的确确是这个目的的体现。"), []
        )

    def test_empty_missing_and_valid(self):
        sections = ["目标", "方法", "结论"]
        findings = self.inspect("## 1. 目标", "文本", "## 2. 方法", sections=sections)
        self.assertEqual([i["category"] for i in findings], ["template", "content"])
        self.assertIn("结论", findings[0]["explanation"])
        self.assertEqual(findings[1]["evidence"][0]["index"], 3)
        self.assertEqual(
            self.inspect(
                "目标", "明确范围", "## 方法", "说明", "第三章 结论", "正文", sections=sections
            ),
            [],
        )

    def test_numbered_list_counts_as_body(self):
        self.assertEqual(self.inspect("## 操作", "1. 选书", "2. 确认", sections=["操作"]), [])

    def test_mismatch_is_one_note_and_does_not_disable_proofreading(self):
        issues = self.inspect("# 周报", "提交文挡。", sections=["阶段", "发现", "计划"])
        self.assertEqual([i["category"] for i in issues], ["typo", "template"])
        self.assertFalse(issues[1]["evidence"])
