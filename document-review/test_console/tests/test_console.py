from io import StringIO

from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import Client, RequestFactory, TestCase
from django.urls import reverse

from classroom.models import Enrollment, StudyGroup, TeachingClass, User, Work
from test_console.middleware import IMPERSONATE_SESSION_KEY, ImpersonationMiddleware
from test_console.models import AuditLog


class MiddlewareTests(TestCase):
    def test_impersonates_from_session(self):
        admin = User.objects.create_user("admin", role=User.Role.ADMIN)
        student = User.objects.create_user("student", role=User.Role.STUDENT)
        request = RequestFactory().get("/")
        request.user = admin
        request.session = {IMPERSONATE_SESSION_KEY: student.pk}
        with self.settings(TEST_CONSOLE_ENABLED=True, TEST_CONSOLE_ADMIN_IDS=[admin.pk]):
            ImpersonationMiddleware(lambda r: None)(request)
        self.assertEqual(request.real_user, admin)
        self.assertEqual(request.user, student)
        self.assertTrue(request.is_impersonating)

    def test_no_impersonation_by_default(self):
        admin = User.objects.create_user("admin", role=User.Role.ADMIN)
        request = RequestFactory().get("/")
        request.user = admin
        request.session = {}
        ImpersonationMiddleware(lambda r: None)(request)
        self.assertEqual(request.real_user, admin)
        self.assertEqual(request.user, admin)
        self.assertFalse(request.is_impersonating)


class ConsoleViewTests(TestCase):
    def setUp(self):
        self.admin = User.objects.create_user("admin", role=User.Role.ADMIN)
        self.teacher = User.objects.create_user("teacher", role=User.Role.TEACHER)
        self.student = User.objects.create_user("student", role=User.Role.STUDENT)
        self.teaching_class = TeachingClass.objects.create(
            course="软件工程", term="2026 秋", name="一班", teacher=self.teacher
        )
        self.group = StudyGroup.objects.create(teaching_class=self.teaching_class, name="一组")
        self.enrollment = Enrollment.objects.create(
            teaching_class=self.teaching_class, student=self.student
        )

    def console_settings(self):
        return self.settings(TEST_CONSOLE_ENABLED=True, TEST_CONSOLE_ADMIN_IDS=[self.admin.pk])

    def test_index_rejected_when_disabled(self):
        self.client.force_login(self.admin)
        self.assertEqual(self.client.get(reverse("test_console:index")).status_code, 403)

    def test_index_rejected_for_non_admin(self):
        with self.console_settings():
            self.client.force_login(self.teacher)
            self.assertEqual(self.client.get(reverse("test_console:index")).status_code, 403)

    def test_index_for_admin(self):
        with self.console_settings():
            self.client.force_login(self.admin)
            response = self.client.get(reverse("test_console:index"))
            self.assertEqual(response.status_code, 200)
            self.assertContains(response, "工程测试控制台")

    def test_create_student(self):
        with self.console_settings():
            self.client.force_login(self.admin)
            response = self.client.post(
                reverse("test_console:create_student"),
                {"username": "new-student", "password": "secret-pass-1"},
            )
            self.assertRedirects(response, reverse("test_console:index"))
            created = User.objects.get(username="new-student")
            self.assertEqual(created.role, User.Role.STUDENT)
            self.assertTrue(
                AuditLog.objects.filter(object_type="user", object_id=created.pk).exists()
            )

    def test_direct_enroll_is_idempotent(self):
        with self.console_settings():
            self.client.force_login(self.admin)
            url = reverse("test_console:enroll")
            data = {"student": self.student.pk, "teaching_class": self.teaching_class.pk}
            self.assertRedirects(self.client.post(url, data), reverse("test_console:index"))
            self.assertRedirects(self.client.post(url, data), reverse("test_console:index"))
            self.assertEqual(
                Enrollment.objects.filter(
                    teaching_class=self.teaching_class, student=self.student
                ).count(),
                1,
            )

    def test_direct_assign_rejects_locked_group(self):
        Work.objects.create(group=self.group, title="需求规格")
        with self.console_settings():
            self.client.force_login(self.admin)
            response = self.client.post(
                reverse("test_console:assign"),
                {"enrollment": self.enrollment.pk, "group": self.group.pk},
            )
            self.assertContains(response, "成员名单已锁定")
            self.enrollment.refresh_from_db()
            self.assertIsNone(self.enrollment.group_id)

    def test_direct_assign_rejects_cross_class(self):
        other_class = TeachingClass.objects.create(
            course="软件工程", term="2026 秋", name="二班", teacher=self.teacher
        )
        other_group = StudyGroup.objects.create(teaching_class=other_class, name="别班组")
        with self.console_settings():
            self.client.force_login(self.admin)
            response = self.client.post(
                reverse("test_console:assign"),
                {"enrollment": self.enrollment.pk, "group": other_group.pk},
            )
            self.assertContains(response, "不能跨班分组")
            self.enrollment.refresh_from_db()
            self.assertIsNone(self.enrollment.group_id)

    def test_impersonate_then_exit(self):
        with self.console_settings():
            self.client.force_login(self.admin)
            response = self.client.post(
                reverse("test_console:impersonate"), {"user": self.student.pk}
            )
            self.assertRedirects(response, reverse("test_console:index"))
            self.assertEqual(self.client.session[IMPERSONATE_SESSION_KEY], self.student.pk)

            index = self.client.get(reverse("test_console:index"))
            self.assertContains(index, "退出代操作")

            # 代操作中不能使用控制台配置
            response = self.client.post(
                reverse("test_console:create_student"),
                {"username": "blocked", "password": "secret-pass-1"},
            )
            self.assertEqual(response.status_code, 403)

            self.assertRedirects(
                self.client.post(reverse("test_console:exit")), reverse("test_console:index")
            )
            self.assertNotIn(IMPERSONATE_SESSION_KEY, self.client.session)

    def test_local_only_and_recheck_session(self):
        with self.console_settings():
            self.client.force_login(self.admin)
            url = reverse("test_console:index")
            switch = reverse("test_console:impersonate")
            remote = {"REMOTE_ADDR": "192.0.2.1", "HTTP_X_FORWARDED_FOR": "127.0.0.1"}
            self.assertEqual(self.client.get(url, **remote).status_code, 403)
            for case in ("remote", "revoked", "inactive"):
                self.client.post(switch, {"user": self.student.pk})
                self.assertIn(IMPERSONATE_SESSION_KEY, self.client.session)
                if case == "inactive":
                    self.student.is_active = False
                    self.student.save()
                with self.settings(
                    TEST_CONSOLE_ADMIN_IDS=[] if case == "revoked" else [self.admin.pk]
                ):
                    denied = self.client.get("/", **(remote if case == "remote" else {}))
                    self.assertEqual(denied.status_code, 403)
                    self.assertNotIn(IMPERSONATE_SESSION_KEY, self.client.session)
                    self.assertEqual(self.client.get("/").wsgi_request.user, self.admin)

    def test_logout_clears_impersonation(self):
        with self.console_settings():
            self.client.force_login(self.admin)
            self.client.post(reverse("test_console:impersonate"), {"user": self.student.pk})
            self.client.post(reverse("logout"))
            self.assertNotIn(IMPERSONATE_SESSION_KEY, self.client.session)
            self.assertFalse(self.client.get("/").wsgi_request.user.is_authenticated)

    def test_duplicate_username_and_group_labels(self):
        other = TeachingClass.objects.create(
            course="软件工程", term="2026 秋", name="二班", teacher=self.teacher
        )
        StudyGroup.objects.create(teaching_class=other, name=self.group.name)
        with self.console_settings():
            self.client.force_login(self.admin)
            page = self.client.post(
                reverse("test_console:create_student"),
                {"username": "student", "password": "secret-pass-1"},
            )
            self.assertContains(page, "用户名已存在")
            self.assertContains(page, "一班 · student · 待分组")
            for course in ("一班", "二班"):
                self.assertContains(page, course + " · 一组")
            self.assertEqual(AuditLog.objects.get(action="create_student").outcome, "invalid")

    def test_denied_configuration_is_logged(self):
        with self.console_settings():
            self.client.force_login(self.admin)
            self.client.post(reverse("test_console:impersonate"), {"user": self.student.pk})
            self.assertEqual(self.client.post(reverse("test_console:assign")).status_code, 403)
            self.assertTrue(
                AuditLog.objects.filter(
                    real_user=self.admin,
                    target_user=self.student,
                    action="assign",
                    outcome="denied",
                ).exists()
            )

    def test_teacher_and_student_allowlisted_by_mistake_cannot_manage(self):
        for user in (self.teacher, self.student):
            self.client.force_login(user)
            with self.settings(TEST_CONSOLE_ENABLED=True, TEST_CONSOLE_ADMIN_IDS=[user.pk]):
                self.assertNotContains(self.client.get("/"), "测试控制台")
                self.assertEqual(self.client.get(reverse("test_console:index")).status_code, 403)
                self.assertEqual(
                    self.client.post(reverse("test_console:create_student")).status_code, 403
                )
                session = self.client.session
                session[IMPERSONATE_SESSION_KEY] = (
                    self.student.pk if user == self.teacher else self.teacher.pk
                )
                session.save()
                self.assertEqual(self.client.get("/").status_code, 403)
                self.assertNotIn(IMPERSONATE_SESSION_KEY, self.client.session)
                self.assertEqual(self.client.get("/").wsgi_request.user, user)

    def test_admin_home_and_teacher_creation(self):
        self.client.force_login(self.admin)
        with self.settings(TEST_CONSOLE_ENABLED=False):
            self.assertContains(self.client.get("/"), "控制台未启用或当前账号未获授权")
        with self.console_settings():
            self.assertRedirects(self.client.get("/"), reverse("test_console:index"))
            self.assertEqual(self.client.get(reverse("class-create")).status_code, 403)
            self.assertEqual(self.client.get(reverse("class-join")).status_code, 403)
            url = reverse("test_console:create_teacher")
            data = {"username": "new-teacher", "password": "teacher-test-01", "role": "admin"}
            self.assertRedirects(self.client.post(url, data), reverse("test_console:index"))
            teacher = User.objects.get(username="new-teacher")
            self.assertEqual(teacher.role, User.Role.TEACHER)
            self.assertTrue(teacher.check_password(data["password"]))
            self.assertFalse(teacher.is_staff or teacher.is_superuser)
            self.assertContains(self.client.post(url, data), "用户名已存在")
            self.assertTrue(
                AuditLog.objects.filter(
                    real_user=self.admin,
                    target_user=teacher,
                    action="create_teacher",
                    outcome="success",
                ).exists()
            )

    def test_disable_restore_and_session_revocation(self):
        with self.console_settings():
            self.client.force_login(self.admin)
            for user in (self.student, self.teacher):
                other = Client()
                other.force_login(user)
                disable = reverse("test_console:disable", args=[user.pk])
                enable = reverse("test_console:enable", args=[user.pk])
                self.assertEqual(self.client.get(disable).status_code, 405)
                self.assertRedirects(self.client.post(disable), reverse("test_console:index"))
                user.refresh_from_db()
                self.assertFalse(user.is_active)
                self.assertFalse(other.get("/").wsgi_request.user.is_authenticated)
                self.client.post(reverse("test_console:impersonate"), {"user": user.pk})
                self.assertNotIn(IMPERSONATE_SESSION_KEY, self.client.session)
                self.assertRedirects(self.client.post(enable), reverse("test_console:index"))
                user.refresh_from_db()
                self.assertTrue(user.is_active)
                self.assertFalse(other.get("/").wsgi_request.user.is_authenticated)
                for action in ("disable", "enable"):
                    self.assertTrue(
                        AuditLog.objects.filter(
                            action=action, target_user=user, real_user=self.admin, outcome="success"
                        ).exists()
                    )
            self.assertTrue(
                Enrollment.objects.filter(pk=self.enrollment.pk, student=self.student).exists()
            )
            self.assertEqual(self.teaching_class.teacher, self.teacher)

    def test_account_actions_cannot_target_admin_or_run_by_proxy(self):
        with self.console_settings():
            self.client.force_login(self.admin)
            self.assertEqual(
                self.client.post(reverse("test_console:disable", args=[self.admin.pk])).status_code,
                404,
            )
            self.client.post(reverse("test_console:impersonate"), {"user": self.admin.pk})
            self.assertNotIn(IMPERSONATE_SESSION_KEY, self.client.session)
            self.client.post(reverse("test_console:impersonate"), {"user": self.student.pk})
            self.assertEqual(
                self.client.post(
                    reverse("test_console:disable", args=[self.teacher.pk])
                ).status_code,
                403,
            )
            self.assertEqual(
                self.client.post(reverse("test_console:create_teacher")).status_code, 403
            )
            self.assertFalse(User.objects.filter(is_active=False).exists())

    def test_teacher_keeps_teaching_permissions_without_admin_access(self):
        with self.settings(
            TEST_CONSOLE_ENABLED=True, TEST_CONSOLE_ADMIN_IDS=[self.admin.pk, self.teacher.pk]
        ):
            self.client.force_login(self.teacher)
            self.assertContains(
                self.client.get(reverse("class-detail", args=[self.teaching_class.pk])), "学生名单"
            )
            self.assertEqual(
                self.client.post(
                    reverse("test_console:disable", args=[self.student.pk])
                ).status_code,
                403,
            )
            self.client.force_login(self.admin)
            response = self.client.post(
                reverse("test_console:impersonate"), {"user": self.teacher.pk}
            )
            self.assertRedirects(response, reverse("test_console:index"))
            self.assertEqual(self.client.get("/").wsgi_request.user, self.teacher)

    def test_seed_demo_does_not_change_existing_accounts(self):
        with self.settings(DEBUG=True):
            call_command("seed_demo", stdout=StringIO())
            admin = User.objects.get(username="root")
            self.assertEqual(admin.role, User.Role.ADMIN)
            self.assertTrue(admin.check_password("123456"))
            self.assertFalse(admin.is_staff or admin.is_superuser)
            with self.settings(TEST_CONSOLE_ENABLED=True, TEST_CONSOLE_ADMIN_IDS=[admin.pk]):
                page = self.client.post(
                    reverse("login"),
                    {"username": admin.username, "password": "123456"},
                    follow=True,
                )
                self.assertContains(page, "师生账号管理")
                self.assertContains(page, reverse("test_console:create_teacher"))
                self.assertNotContains(page, reverse("test_console:disable", args=[admin.pk]))
            admin.set_password("changed-local-password")
            admin.save()
            call_command("seed_demo", stdout=StringIO())
            admin.refresh_from_db()
            self.assertTrue(admin.check_password("changed-local-password"))

    def test_upgrade_retains_foreign_keys_and_rolls_back_on_collision(self):
        with self.settings(DEBUG=True):
            self.teacher.username = "demo-teacher-1"
            self.teacher.set_password("Local-review-demo-01")
            self.teacher.save()
            conflict = User.objects.create_user("学生二", role=User.Role.STUDENT)
            old_student = User.objects.create_user(
                "demo-student-2", password="Local-review-demo-01", role=User.Role.STUDENT
            )
            with self.assertRaises(CommandError):
                call_command("seed_demo", "--upgrade", stdout=StringIO())
            self.assertFalse(User.objects.filter(username="root").exists())
            self.teacher.refresh_from_db()
            self.assertEqual(self.teacher.username, "demo-teacher-1")
            conflict.username = "普通学生"
            conflict.save()
            call_command("seed_demo", "--upgrade", stdout=StringIO())
            self.teaching_class.refresh_from_db()
            self.assertEqual(self.teaching_class.teacher.username, "教师一")
            self.assertTrue(self.teaching_class.teacher.check_password("jiaoshiyi"))
            old_student.refresh_from_db()
            self.assertEqual(old_student.username, "学生二")
            self.assertTrue(old_student.check_password("xueshenger"))
            self.assertTrue(User.objects.filter(pk=conflict.pk, username="普通学生").exists())
