from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from classroom.models import User

# 仅用于本机虚构数据。旧名仅用于显式升级，不是可登录的别名。
ACCOUNTS = (
    ("demo-admin", "root", "123456", User.Role.ADMIN),
    ("demo-teacher-1", "教师一", "jiaoshiyi", User.Role.TEACHER),
    ("demo-teacher-2", "教师二", "jiaoshier", User.Role.TEACHER),
    ("demo-student-1", "学生一", "xueshengyi", User.Role.STUDENT),
    ("demo-student-2", "学生二", "xueshenger", User.Role.STUDENT),
)


class Command(BaseCommand):
    help = "创建本机课程演示账号"

    def add_arguments(self, parser):
        parser.add_argument("--upgrade", action="store_true", help="原地更新旧版默认演示账号")

    @transaction.atomic
    def handle(self, *args, **options):
        if not settings.DEBUG:
            raise CommandError("演示账号只在本机开发配置中创建。")
        for old_name, name, password, role in ACCOUNTS:
            old = User.objects.filter(username=old_name).first()
            current = User.objects.filter(username=name).first()
            if old:
                if not options["upgrade"]:
                    raise CommandError("检测到旧版演示账号，请确认后运行 seed_demo --upgrade。")
                if (
                    current
                    or old.role != role
                    or old.is_staff
                    or old.is_superuser
                    or not old.check_password("Local-review-demo-01")
                ):
                    raise CommandError(f"{old_name} 已更改或 {name} 被占用，取消整批更新。")
                old.username = name
                old.set_password(password)
                old.save(update_fields=["username", "password"])
                self.stdout.write(f"已更新 {name}")
            elif current:
                if current.role != role or current.is_staff or current.is_superuser:
                    raise CommandError(f"{name} 已被其他角色占用，未修改现有账号。")
                self.stdout.write(f"已存在 {name}")
            else:
                User.objects.create_user(username=name, password=password, role=role)
                self.stdout.write(f"已创建 {name}")
