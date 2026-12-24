"""统一身份、归属与审计接口（任务 C 提供给 A、B）。

``can_submit`` / ``can_read`` / ``can_review`` 是真实权限判断，不依赖测试替身；
``audit`` 持久化一次业务动作的结果，供 A、B 在读写入口记录。
"""

from django.conf import settings
from django.db import DatabaseError

from classroom.models import Enrollment, User
from test_console.models import AuditLog


class AuditUnavailable(Exception):
    pass


def is_console_admin(request):
    user = request.real_user
    return (
        settings.TEST_CONSOLE_ENABLED
        and request.META.get("REMOTE_ADDR") in {"127.0.0.1", "::1"}
        and user.is_authenticated
        and user.is_active
        and user.role == User.Role.ADMIN
        and user.pk in settings.TEST_CONSOLE_ADMIN_IDS
    )


def managed_accounts():
    return User.objects.filter(
        role__in=[User.Role.STUDENT, User.Role.TEACHER], is_staff=False, is_superuser=False
    )


def impersonation_targets():
    return managed_accounts().filter(is_active=True)


def can_submit(user, group) -> bool:
    """只有本组学生可以提交。"""
    if not getattr(user, "is_authenticated", False) or not user.is_active:
        return False
    if user.role != User.Role.STUDENT:
        return False
    return Enrollment.objects.filter(
        student=user, group=group, teaching_class=group.teaching_class
    ).exists()


def can_read(user, work) -> bool:
    """本组学生或负责教师可以读取作品。"""
    if not getattr(user, "is_authenticated", False) or not user.is_active:
        return False
    if user.role == User.Role.TEACHER:
        return work.group.teaching_class.teacher_id == user.id
    if user.role == User.Role.STUDENT:
        return Enrollment.objects.filter(
            student=user,
            group=work.group,
            teaching_class=work.group.teaching_class,
        ).exists()
    return False


def can_review(user, work) -> bool:
    """只有负责教师可以复核。"""
    if not getattr(user, "is_authenticated", False) or not user.is_active:
        return False
    if user.role != User.Role.TEACHER:
        return False
    return work.group.teaching_class.teacher_id == user.id


def audit(request, *, action, object_type, object_id, outcome, target_user=None) -> None:
    """记录一次业务动作的结果。

    ``request.real_user`` 为真实操作者；代操作时 ``request.user`` 为业务身份、
    ``request.is_impersonating`` 为真，此时同时记录目标身份。
    """
    real_user = getattr(request, "real_user", request.user)
    if getattr(request, "is_impersonating", False):
        target_user = request.user
    try:
        AuditLog.objects.create(
            real_user=real_user,
            target_user=target_user,
            action=action,
            object_type=object_type,
            object_id=object_id,
            outcome=outcome,
        )
    except DatabaseError as exc:
        raise AuditUnavailable from exc
