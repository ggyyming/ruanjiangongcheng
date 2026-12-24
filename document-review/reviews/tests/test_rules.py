"""规则引擎测试：任务书固定文本表的正反例。"""

from django.test import SimpleTestCase

from reviews.rules import run_rules
from reviews.tests.factories import texts_to_segments

TEMPLATE = "template"
VAGUE = "vague"
ACCEPTANCE = "acceptance"
TERM = "term"
MANUAL = "manual"


def titles(issues, category=None):
    found = [
        issue["title"] for issue in issues if category is None or issue["category"] == category
    ]
    return found


class TemplateSectionRuleTests(SimpleTestCase):
    def test_missing_all_sections(self):
        issues = run_rules(texts_to_segments(["系统应尽快返回结果。"]))
        missing = [t for t in titles(issues, TEMPLATE) if t.startswith("缺少内容项")]
        self.assertEqual(len(missing), 8)
        self.assertIn("缺少内容项：TPL-06", missing)
        for issue in issues:
            if issue["category"] == TEMPLATE and issue["title"].startswith("缺少内容项"):
                self.assertEqual(issue["template_ref"][:4], "TPL-")
                # 缺项不编造行号：无对应原文时不附位置
                self.assertEqual(issue["evidence"], [])

    def test_reference_without_content_prompts_missing(self):
        """无 TPL-06 内容时引用 TPL-06 应提示缺项。"""
        issues = run_rules(texts_to_segments(["本文参考模板编号 TPL-06。"]))
        self.assertIn("缺少内容项：TPL-06", titles(issues, TEMPLATE))

    def test_empty_heading_prompts_content_pending(self):
        """只有“质量要求”标题时提示内容待补充。"""
        issues = run_rules(texts_to_segments(["## 6. 质量要求"]))
        self.assertIn("内容待补充：TPL-06", titles(issues, TEMPLATE))
        found = [i for i in issues if i["title"] == "内容待补充：TPL-06"][0]
        self.assertEqual(found["evidence"][0]["text"], "## 6. 质量要求")

    def test_not_applicable_without_reason(self):
        issues = run_rules(texts_to_segments(["不适用"]))
        self.assertIn("不适用说明缺少理由", titles(issues, TEMPLATE))

    def test_not_applicable_with_reason_manual_check(self):
        issues = run_rules(texts_to_segments(["资金要求不适用，因为本系统不涉及在线支付。"]))
        self.assertIn("不适用内容需人工核对", titles(issues, MANUAL))
        self.assertNotIn("不适用说明缺少理由", titles(issues, TEMPLATE))

    def test_mapping_to_existing_section_satisfies(self):
        """TPL-06 见第 4 节，第 4 节写有质量要求：不提示缺项。"""
        issues = run_rules(
            texts_to_segments(
                [
                    "角色与权限见 TPL-06 见第 4 节",
                    "## 4. 质量要求",
                    "安全要求：登录必须校验身份。",
                ]
            )
        )
        self.assertNotIn("缺少内容项：TPL-06", titles(issues, TEMPLATE))
        self.assertNotIn("内容待补充：TPL-06", titles(issues, TEMPLATE))

    def test_mapping_requires_body_at_exact_target(self):
        for mapping in ("TPL-06 见第4节", "TPL-06 见第 4 节"):
            for lines, missing in [
                (["## 4. 性能约束", "两秒内完成"], False),
                (["## 4. 性能约束", "## 6. 其他", "两秒内完成"], True),
                (["## 6. 性能约束", "两秒内完成"], True),
                (["## 40. 性能约束", "两秒内完成"], True),
            ]:
                with self.subTest(mapping=mapping, lines=lines):
                    issues = run_rules(texts_to_segments([mapping, *lines]))
                    self.assertEqual(any(i["template_ref"] == "TPL-06" for i in issues), missing)

    def test_template_id_heading(self):
        issues = run_rules(texts_to_segments(["# TPL-06", "延迟低于两秒"]))
        self.assertFalse(any(i["template_ref"] == "TPL-06" for i in issues))

    def test_heading_with_content_satisfies(self):
        issues = run_rules(texts_to_segments(["## 6. 质量要求", "可用性要求：页面 3 秒内可操作。"]))
        self.assertNotIn("缺少内容项：TPL-06", titles(issues, TEMPLATE))
        self.assertNotIn("内容待补充：TPL-06", titles(issues, TEMPLATE))


class VagueWordRuleTests(SimpleTestCase):
    def test_each_word_triggers(self):
        issues = run_rules(texts_to_segments(["系统应尽快返回结果。"]))
        self.assertIn("模糊表述：“尽快”", titles(issues, VAGUE))
        issues = run_rules(texts_to_segments(["响应适当即可", "及时返回", "界面友好"]))
        vague = titles(issues, VAGUE)
        self.assertIn("模糊表述：“适当”", vague)
        self.assertIn("模糊表述：“及时”", vague)
        self.assertIn("模糊表述：“友好”", vague)

    def test_plain_sentence_not_triggered(self):
        issues = run_rules(texts_to_segments(["提交成功后显示版本号。"]))
        self.assertEqual(titles(issues, VAGUE), [])


class AcceptanceRuleTests(SimpleTestCase):
    def test_requirement_without_acceptance(self):
        issues = run_rules(texts_to_segments(["R-01 用户可以提交申请"]))
        self.assertIn("需求 R-01 缺少验收条件", titles(issues, ACCEPTANCE))

    def test_same_line_acceptance_satisfies(self):
        issues = run_rules(texts_to_segments(["R-01 用户可以提交申请，验收：提交后显示申请编号"]))
        self.assertEqual(titles(issues, ACCEPTANCE), [])

    def test_related_acceptance_by_id_satisfies(self):
        issues = run_rules(
            texts_to_segments(["R-01 用户可以提交申请", "R-01 验收：提交后显示申请编号"])
        )
        self.assertEqual(titles(issues, ACCEPTANCE), [])

    def test_exact_identifier_and_empty_acceptance(self):
        for other in ("R-010", "DR-R-01"):
            for marker in ("验收：", "验收标准：", "验收条件：  。"):
                issues = run_rules(texts_to_segments([f"R-01 {marker}", f"{other} 验收：可见编号"]))
                self.assertEqual(list(titles(issues, ACCEPTANCE)), ["需求 R-01 缺少验收条件"])

    def test_other_requirement_does_not_offset(self):
        """不能拿 R-02 的依据抵消 R-01。"""
        issues = run_rules(texts_to_segments(["R-01 用户可以提交申请", "R-02 验收：返回成功提示"]))
        self.assertIn("需求 R-01 缺少验收条件", titles(issues, ACCEPTANCE))
        self.assertNotIn("需求 R-02 缺少验收条件", titles(issues, ACCEPTANCE))


class TermRuleTests(SimpleTestCase):
    def test_pair_appears_together(self):
        issues = run_rules(texts_to_segments(["学生提交申请", "读者查看进度"]))
        term = titles(issues, TERM)
        self.assertIn("术语不一致：“学生”/“读者”", term)
        found = [i for i in issues if i["category"] == TERM][0]
        self.assertEqual(len(found["evidence"]), 2)

    def test_teacher_pair(self):
        issues = run_rules(texts_to_segments(["教师审核", "老师复核"]))
        self.assertIn("术语不一致：“教师”/“老师”", titles(issues, TERM))

    def test_single_term_not_triggered(self):
        self.assertEqual(titles(run_rules(texts_to_segments(["学生提交申请"])), TERM), [])
        self.assertEqual(titles(run_rules(texts_to_segments(["教师审核"])), TERM), [])


class ManualRuleTests(SimpleTestCase):
    def test_unnumbered_requirement_flagged(self):
        issues = run_rules(texts_to_segments(["需要支持上传 PDF 文件。"]))
        self.assertIn("未编号需求需人工核对", titles(issues, MANUAL))

    def test_numbered_requirement_not_manual(self):
        issues = run_rules(texts_to_segments(["R-01 用户可以提交申请"]))
        self.assertNotIn("未编号需求需人工核对", titles(issues, MANUAL))
