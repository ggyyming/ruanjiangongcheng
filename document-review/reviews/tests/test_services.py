"""审查服务测试：执行状态、失败重试、教师决定与解决、班级摘要。"""

from unittest.mock import patch

from django.core.exceptions import PermissionDenied, ValidationError
from django.test import TestCase

from reviews.models import Decision, Issue, ReviewRun, ReviewTask
from reviews.services import (
    decide_issue,
    resolve_issue,
    retry_review,
    review_status,
    review_summary,
    start_review,
)
from reviews.tests.factories import (
    make_class,
    make_student,
    make_teacher,
    make_version,
    make_work,
    texts_to_segments,
)
from submissions.models import DocumentVersion


class ReviewRunTests(TestCase):
    def setUp(self):
        self.teacher = make_teacher()
        self.student_outside = make_student()
        self.teaching_class = make_class(self.teacher)
        self.work = make_work(self.teaching_class)
        self.version = make_version(
            self.work,
            1,
            texts_to_segments(["# 需求规格说明书", "## 6. 质量要求", "安全要求：登录校验。"]),
        )

    def test_start_review_completes_and_publishes_issues(self):
        start_review(version_id=self.version.id)
        task = ReviewTask.objects.get(version=self.version)
        self.assertEqual(task.status, ReviewTask.Status.COMPLETED)
        self.assertEqual(task.template_id, "TPL-COURSE-01")
        self.assertEqual(task.template_version, "v2.0")
        # 其余七个章节缺项
        missing = Issue.objects.filter(
            task=task, category=Issue.Category.TEMPLATE, title__startswith="缺少内容项"
        )
        self.assertEqual(missing.count(), 7)
        self.assertEqual(ReviewRun.objects.filter(task=task).count(), 1)

    def test_start_review_idempotent_after_success(self):
        start_review(version_id=self.version.id)
        start_review(version_id=self.version.id)
        task = ReviewTask.objects.get(version=self.version)
        self.assertEqual(Issue.objects.filter(task=task).count(), 7)
        self.assertEqual(ReviewRun.objects.filter(task=task).count(), 1)

    def test_failure_keeps_record_and_no_partial_issues(self):
        with patch("reviews.services.run_rules", side_effect=RuntimeError("规则崩溃")):
            start_review(version_id=self.version.id)
        task = ReviewTask.objects.get(version=self.version)
        self.assertEqual(task.status, ReviewTask.Status.FAILED)
        self.assertEqual(task.error_message, "规则崩溃")
        self.assertEqual(Issue.objects.filter(task=task).count(), 0)
        run = ReviewRun.objects.get(task=task)
        self.assertEqual(run.status, ReviewRun.Status.FAILED)
        # 失败不改变版本本身
        self.assertEqual(DocumentVersion.objects.count(), 1)

    def test_retry_after_failure_keeps_history(self):
        with patch("reviews.services.run_rules", side_effect=RuntimeError("规则崩溃")):
            start_review(version_id=self.version.id)
        with patch("test_console.api.can_read", return_value=True):
            retry_review(user=self.teacher, version_id=self.version.id)
        task = ReviewTask.objects.get(version=self.version)
        self.assertEqual(task.status, ReviewTask.Status.COMPLETED)
        runs = list(ReviewRun.objects.filter(task=task))
        self.assertEqual(len(runs), 2)
        self.assertEqual(runs[0].status, ReviewRun.Status.FAILED)
        self.assertEqual(runs[1].status, ReviewRun.Status.COMPLETED)
        self.assertEqual(DocumentVersion.objects.count(), 1)

    def test_retry_rejected_unless_failed(self):
        start_review(version_id=self.version.id)
        with patch("test_console.api.can_read", return_value=True):
            with self.assertRaises(ValidationError):
                retry_review(user=self.teacher, version_id=self.version.id)
        fresh = make_version(self.work, 2)
        with patch("test_console.api.can_read", return_value=True):
            with self.assertRaises(ValidationError):
                retry_review(user=self.teacher, version_id=fresh.id)

    def test_retry_requires_read_permission(self):
        with patch("reviews.services.run_rules", side_effect=RuntimeError("规则崩溃")):
            start_review(version_id=self.version.id)
        with patch("test_console.api.can_read", return_value=False):
            with self.assertRaises(PermissionDenied):
                retry_review(user=self.student_outside, version_id=self.version.id)

    def test_review_status_defaults_to_pending(self):
        fresh = make_version(self.work, 2)
        self.assertEqual(review_status(fresh.id), ReviewTask.Status.PENDING)
        start_review(version_id=fresh.id)
        self.assertEqual(review_status(fresh.id), ReviewTask.Status.COMPLETED)


class ReviewSummaryTests(TestCase):
    def setUp(self):
        self.teacher = make_teacher()
        self.teaching_class = make_class(self.teacher)
        self.work = make_work(self.teaching_class)
        self.v1 = make_version(
            self.work, 1, texts_to_segments(["# 需求规格说明书", "## 6. 质量要求", "登录校验。"])
        )
        start_review(version_id=self.v1.id)

    def test_no_version(self):
        empty_work = make_work(self.teaching_class, group_name="空组")
        summary = review_summary(empty_work.id)
        self.assertEqual(
            summary,
            {
                "version_id": None,
                "status": None,
                "pending_count": None,
                "unverified_count": None,
                "has_history_open": False,
            },
        )

    def test_pending_version_counts_none(self):
        v2 = make_version(self.work, 2)
        summary = review_summary(self.work.id)
        self.assertEqual(summary["version_id"], v2.id)
        self.assertEqual(summary["status"], ReviewTask.Status.PENDING)
        self.assertIsNone(summary["pending_count"])
        self.assertIsNone(summary["unverified_count"])

    def test_failed_version_counts_none(self):
        v2 = make_version(self.work, 2)
        with patch("reviews.services.run_rules", side_effect=RuntimeError("崩溃")):
            start_review(version_id=v2.id)
        summary = review_summary(self.work.id)
        self.assertEqual(summary["status"], ReviewTask.Status.FAILED)
        self.assertIsNone(summary["pending_count"])
        self.assertIsNone(summary["unverified_count"])

    def test_completed_zero_issue_counts_zero(self):
        v2 = make_version(
            self.work,
            2,
            texts_to_segments(
                [
                    "## 1. 背景、目标与范围",
                    "课程系统。",
                    "## 2. 角色与权限",
                    "教师与学生。",
                    "## 3. 功能需求与用例",
                    "R-01 提交文档，验收：有编号。",
                    "## 4. 业务规则与待确认项",
                    "无。",
                    "## 5. 术语、数据与状态",
                    "术语表。",
                    "## 6. 质量要求",
                    "安全要求。",
                    "## 7. 验收标准与需求追踪",
                    "映射表。",
                    "## 8. 来源、版本与限制",
                    "版本 1.0。",
                ]
            ),
        )
        start_review(version_id=v2.id)
        summary = review_summary(self.work.id)
        self.assertEqual(summary["version_id"], v2.id)
        self.assertEqual(summary["status"], ReviewTask.Status.COMPLETED)
        self.assertEqual(summary["pending_count"], 0)
        self.assertEqual(summary["unverified_count"], 0)

    def test_counts_latest_only_and_history_open(self):
        v1_task = ReviewTask.objects.get(version=self.v1)
        # v1 全部候选处理完毕（历史无未结），v2 通过并清空全部章节
        with patch("test_console.api.can_review", return_value=True):
            for v1_issue in Issue.objects.filter(task=v1_task):
                decide_issue(
                    user=self.teacher,
                    issue_id=v1_issue.id,
                    decision="reject",
                    reason="已驳回",
                )
        v2 = make_version(
            self.work,
            2,
            texts_to_segments(
                [
                    "## 1. 背景、目标与范围",
                    "课程系统。",
                    "## 2. 角色与权限",
                    "教师与学生。",
                    "## 3. 功能需求与用例",
                    "R-01 提交文档，验收：有编号。",
                    "## 4. 业务规则与待确认项",
                    "无。",
                    "## 5. 术语、数据与状态",
                    "术语表。",
                    "## 6. 质量要求",
                    "安全要求。",
                    "## 7. 验收标准与需求追踪",
                    "映射表。",
                    "## 8. 来源、版本与限制",
                    "版本 1.0。",
                ]
            ),
        )
        start_review(version_id=v2.id)
        v2_task = ReviewTask.objects.get(version=v2)
        Issue.objects.create(
            task=v2_task, category=Issue.Category.VAGUE, title="新候选", evidence=[]
        )
        summary = review_summary(self.work.id)
        self.assertEqual(summary["version_id"], v2.id)
        self.assertEqual(summary["pending_count"], 1)  # 只有 v2 的新候选
        self.assertEqual(summary["unverified_count"], 0)
        # v1 的候选全部驳回：历史无未结
        self.assertFalse(summary["has_history_open"])
        # v1 再出现未决定问题时历史未结
        Issue.objects.create(
            task=v1_task, category=Issue.Category.MANUAL, title="旧版遗留", evidence=[]
        )
        summary = review_summary(self.work.id)
        self.assertTrue(summary["has_history_open"])


class DecisionAndResolutionTests(TestCase):
    def setUp(self):
        self.teacher = make_teacher()
        self.other_teacher = make_teacher("other-teacher")
        self.teaching_class = make_class(self.teacher)
        self.work = make_work(self.teaching_class)
        self.v1 = make_version(self.work, 1, texts_to_segments(["系统应尽快返回结果。"]))
        start_review(version_id=self.v1.id)
        task = ReviewTask.objects.get(version=self.v1)
        self.issue = Issue.objects.get(task=task, category=Issue.Category.VAGUE)

    def test_decide_requires_reason_and_valid_choice(self):
        with patch("test_console.api.can_review", return_value=True):
            with self.assertRaises(ValidationError):
                decide_issue(
                    user=self.teacher, issue_id=self.issue.id, decision="confirm", reason="  "
                )
            with self.assertRaises(ValidationError):
                decide_issue(
                    user=self.teacher, issue_id=self.issue.id, decision="bad", reason="理由"
                )
            decide_issue(
                user=self.teacher, issue_id=self.issue.id, decision="confirm", reason="确实模糊"
            )
        decision = self.issue.latest_decision
        self.assertEqual(decision.decision, Decision.Choice.CONFIRM)
        self.assertEqual(decision.decided_by, self.teacher)

    def test_decide_keeps_history_and_latest_wins(self):
        with patch("test_console.api.can_review", return_value=True):
            decide_issue(
                user=self.teacher, issue_id=self.issue.id, decision="confirm", reason="先确认"
            )
            decide_issue(
                user=self.teacher, issue_id=self.issue.id, decision="unverified", reason="再核实"
            )
        self.assertEqual(self.issue.decisions.count(), 2)
        self.assertEqual(self.issue.latest_decision.decision, Decision.Choice.UNVERIFIED)

    def test_decide_requires_teacher(self):
        with patch("test_console.api.can_review", return_value=False):
            with self.assertRaises(PermissionDenied):
                decide_issue(
                    user=self.other_teacher,
                    issue_id=self.issue.id,
                    decision="reject",
                    reason="理由",
                )

    def test_resolve_flow_and_guards(self):
        with patch("test_console.api.can_review", return_value=True):
            decide_issue(
                user=self.teacher, issue_id=self.issue.id, decision="confirm", reason="确认"
            )
            # 仅已确认问题可解决
            issue2 = Issue.objects.create(
                task=self.issue.task,
                category=Issue.Category.MANUAL,
                title="未确认问题",
                evidence=[],
            )
            with self.assertRaises(ValidationError):
                resolve_issue(
                    user=self.teacher, issue_id=issue2.id, revision_id=self.v1.id, reason="依据"
                )
            # 相同或更早版本拒绝
            with self.assertRaises(ValidationError):
                resolve_issue(
                    user=self.teacher, issue_id=self.issue.id, revision_id=self.v1.id, reason="依据"
                )
            # 跨作品拒绝
            other_work = make_work(self.teaching_class, group_name="他组")
            other_version = make_version(other_work, 5)
            with self.assertRaises(ValidationError):
                resolve_issue(
                    user=self.teacher,
                    issue_id=self.issue.id,
                    revision_id=other_version.id,
                    reason="依据",
                )
            # 空依据拒绝
            with self.assertRaises(ValidationError):
                resolve_issue(
                    user=self.teacher, issue_id=self.issue.id, revision_id=self.v1.id, reason=" "
                )
            # 更高版本 + 依据 → 成功
            v2 = make_version(self.work, 2)
            resolve_issue(
                user=self.teacher, issue_id=self.issue.id, revision_id=v2.id, reason="v2 已修改措辞"
            )
        self.assertEqual(self.issue.resolution.revision, v2)
        self.assertEqual(self.issue.resolution.resolved_by, self.teacher)
        # 已解决后不可重复解决、不可改判
        with patch("test_console.api.can_review", return_value=True):
            with self.assertRaises(ValidationError):
                resolve_issue(
                    user=self.teacher, issue_id=self.issue.id, revision_id=v2.id, reason="再次"
                )
            with self.assertRaises(ValidationError):
                decide_issue(
                    user=self.teacher, issue_id=self.issue.id, decision="reject", reason="改判"
                )

    def test_resolve_requires_teacher(self):
        with patch("test_console.api.can_review", return_value=True):
            decide_issue(
                user=self.teacher, issue_id=self.issue.id, decision="confirm", reason="确认"
            )
        v2 = make_version(self.work, 2)
        with patch("test_console.api.can_review", return_value=False):
            with self.assertRaises(PermissionDenied):
                resolve_issue(
                    user=self.other_teacher,
                    issue_id=self.issue.id,
                    revision_id=v2.id,
                    reason="依据",
                )
        self.assertIsNone(self.issue.resolution)


class WorkIsolationTests(TestCase):
    """两组各有同名问题：处理一组不影响另一组；学生与跨班教师不能写入。"""

    def setUp(self):
        self.teacher = make_teacher()
        self.other_teacher = make_teacher("other-teacher")
        self.student = make_student()
        self.teaching_class = make_class(self.teacher)
        self.work_a = make_work(self.teaching_class, group_name="甲组")
        self.work_b = make_work(self.teaching_class, group_name="乙组")
        for work in (self.work_a, self.work_b):
            version = make_version(
                work, 1, texts_to_segments(["# 需求规格说明书", "系统应尽快返回结果。"])
            )
            start_review(version_id=version.id)
        self.issue_a = Issue.objects.get(
            task__version__work=self.work_a, category=Issue.Category.VAGUE
        )
        self.issue_b = Issue.objects.get(
            task__version__work=self.work_b, category=Issue.Category.VAGUE
        )
        self.assertEqual(self.issue_a.title, self.issue_b.title)

    def test_deciding_one_work_leaves_other_untouched(self):
        with patch("test_console.api.can_review", return_value=True):
            decide_issue(
                user=self.teacher, issue_id=self.issue_a.id, decision="confirm", reason="确认"
            )
        self.assertIsNotNone(self.issue_a.latest_decision)
        self.assertIsNone(self.issue_b.latest_decision)

    def test_student_and_cross_class_teacher_cannot_decide(self):
        with patch("test_console.api.can_review", return_value=False):
            with self.assertRaises(PermissionDenied):
                decide_issue(
                    user=self.student, issue_id=self.issue_a.id, decision="confirm", reason="理由"
                )
            with self.assertRaises(PermissionDenied):
                decide_issue(
                    user=self.other_teacher,
                    issue_id=self.issue_a.id,
                    decision="reject",
                    reason="理由",
                )
        self.assertIsNone(self.issue_a.latest_decision)

    def test_summary_counts_do_not_mix_works(self):
        with patch("test_console.api.can_review", return_value=True):
            decide_issue(
                user=self.teacher, issue_id=self.issue_a.id, decision="reject", reason="驳回"
            )
        summary_a = review_summary(self.work_a.id)
        summary_b = review_summary(self.work_b.id)
        self.assertEqual(summary_a["pending_count"], 9)  # 十个候选减去已驳回的模糊项
        self.assertEqual(summary_b["pending_count"], 10)
