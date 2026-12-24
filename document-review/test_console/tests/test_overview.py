from unittest.mock import patch

from django.test import TestCase
from django.urls import reverse

from classroom.models import StudyGroup, TeachingClass, User, Work
from submissions.testing import create_test_version


class OverviewTests(TestCase):
    def setUp(self):
        self.teacher = User.objects.create_user("teacher", role=User.Role.TEACHER)
        self.teaching_class = TeachingClass.objects.create(
            course="软件工程", term="2026 秋", name="一班", teacher=self.teacher
        )
        self.submitted = StudyGroup.objects.create(teaching_class=self.teaching_class, name="一组")
        self.unsubmitted = StudyGroup.objects.create(
            teaching_class=self.teaching_class, name="二组"
        )
        self.work = Work.objects.create(group=self.submitted, title="一组需求规格")
        create_test_version(self.work, number=2, segments=[])

    def overview_url(self):
        return reverse("class-detail", args=[self.teaching_class.pk])

    def test_overview_shows_unsubmitted_and_summary(self):
        summary = {
            "version_id": 9,
            "status": "completed",
            "pending_count": 2,
            "unverified_count": 1,
            "has_history_open": True,
        }
        self.client.force_login(self.teacher)
        with patch("reviews.services.review_summary", return_value=summary):
            response = self.client.get(self.overview_url())
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "一组")
        self.assertContains(response, "二组")
        self.assertContains(response, "未提交")
        self.assertContains(response, "v2")
        self.assertContains(response, "已完成")
        self.assertContains(response, ">2<")
        self.assertContains(response, ">1<")

    def test_overview_shows_failed_explicitly(self):
        summary = {
            "version_id": 9,
            "status": "failed",
            "pending_count": None,
            "unverified_count": None,
            "has_history_open": False,
        }
        self.client.force_login(self.teacher)
        with patch("reviews.services.review_summary", return_value=summary):
            response = self.client.get(self.overview_url())
        self.assertContains(response, "审查失败")
