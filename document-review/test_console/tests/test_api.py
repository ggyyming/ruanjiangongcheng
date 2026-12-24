from django.contrib.auth.models import AnonymousUser
from django.test import TestCase

from classroom.models import Enrollment, StudyGroup, TeachingClass, User, Work
from test_console import api
from test_console.models import AuditLog


class PermissionTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.teacher = User.objects.create_user("teacher", role=User.Role.TEACHER)
        cls.other_teacher = User.objects.create_user("other-teacher", role=User.Role.TEACHER)
        cls.student = User.objects.create_user("student", role=User.Role.STUDENT)
        cls.other_student = User.objects.create_user("other-student", role=User.Role.STUDENT)
        cls.waiting = User.objects.create_user("waiting", role=User.Role.STUDENT)
        cls.teaching_class = TeachingClass.objects.create(
            course="软件工程", term="2026 秋", name="一班", teacher=cls.teacher
        )
        cls.other_class = TeachingClass.objects.create(
            course="软件工程", term="2026 秋", name="二班", teacher=cls.other_teacher
        )
        cls.group = StudyGroup.objects.create(teaching_class=cls.teaching_class, name="一组")
        cls.other_group = StudyGroup.objects.create(teaching_class=cls.teaching_class, name="二组")
        cls.work = Work.objects.create(group=cls.group, title="一组需求规格")
        Enrollment.objects.create(
            teaching_class=cls.teaching_class, student=cls.student, group=cls.group
        )
        Enrollment.objects.create(
            teaching_class=cls.teaching_class, student=cls.other_student, group=cls.other_group
        )
        Enrollment.objects.create(teaching_class=cls.teaching_class, student=cls.waiting)

    def test_can_submit_only_group_member(self):
        self.assertTrue(api.can_submit(self.student, self.group))
        self.assertFalse(api.can_submit(self.other_student, self.group))
        self.assertFalse(api.can_submit(self.waiting, self.group))
        self.assertFalse(api.can_submit(self.teacher, self.group))
        self.assertFalse(api.can_submit(AnonymousUser(), self.group))

    def test_can_read_group_or_responsible_teacher(self):
        self.assertTrue(api.can_read(self.student, self.work))
        self.assertTrue(api.can_read(self.teacher, self.work))
        self.assertFalse(api.can_read(self.other_teacher, self.work))
        self.assertFalse(api.can_read(self.other_student, self.work))
        self.assertFalse(api.can_read(self.waiting, self.work))
        self.assertFalse(api.can_read(AnonymousUser(), self.work))

    def test_can_review_only_responsible_teacher(self):
        self.assertTrue(api.can_review(self.teacher, self.work))
        self.assertFalse(api.can_review(self.other_teacher, self.work))
        self.assertFalse(api.can_review(self.student, self.work))
        self.assertFalse(api.can_review(AnonymousUser(), self.work))


class AuditTests(TestCase):
    def test_audit_records_real_and_target_user(self):
        admin = User.objects.create_user("admin", role=User.Role.TEACHER)
        student = User.objects.create_user("student", role=User.Role.STUDENT)

        class Request:
            pass

        request = Request()
        request.user = student
        request.real_user = admin
        request.is_impersonating = True
        api.audit(request, action="download", object_type="version", object_id=7, outcome="denied")
        log = AuditLog.objects.get()
        self.assertEqual(log.real_user, admin)
        self.assertEqual(log.target_user, student)
        self.assertEqual(log.action, "download")
        self.assertEqual(log.object_type, "version")
        self.assertEqual(log.object_id, 7)
        self.assertEqual(log.outcome, "denied")

    def test_audit_without_impersonation_has_no_target(self):
        admin = User.objects.create_user("admin", role=User.Role.TEACHER)

        class Request:
            user = admin
            real_user = admin
            is_impersonating = False

        api.audit(Request, action="results", object_type="group", object_id=1, outcome="success")
        log = AuditLog.objects.get()
        self.assertEqual(log.real_user, admin)
        self.assertIsNone(log.target_user)
