"""工程测试控制台页面。

默认关闭：需在本机显式配置 ``TEST_CONSOLE_ENABLED`` 和 ``TEST_CONSOLE_ADMIN_IDS``。
管理员本人可创建学生、直接入班、分组和切换身份；代操作中只能使用目标账号
本来的业务权限，且禁止嵌套切换与控制台配置。
"""

from django.conf import settings
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.shortcuts import redirect, render
from django.views.decorators.http import require_POST

from classroom.models import Enrollment, TeachingClass, User
from classroom.services import assignment_error
from test_console.api import audit
from test_console.forms import (
    CreateStudentForm,
    DirectAssignForm,
    DirectEnrollForm,
    ImpersonateForm,
)
from test_console.middleware import IMPERSONATE_SESSION_KEY


def console_enabled():
    return bool(getattr(settings, "TEST_CONSOLE_ENABLED", False))


def console_admin_ids():
    return set(getattr(settings, "TEST_CONSOLE_ADMIN_IDS", []))


def is_console_admin(user):
    return (
        console_enabled()
        and getattr(user, "is_authenticated", False)
        and user.id in console_admin_ids()
    )


def _require_console(request):
    """控制台访问前置检查（代操作中仍允许查看退出入口）。"""
    if not is_console_admin(request.real_user):
        raise PermissionDenied("无权访问测试控制台。")


def _require_configure(request):
    """控制台配置操作前置检查（代操作中禁止配置）。"""
    _require_console(request)
    if request.is_impersonating:
        raise PermissionDenied("代操作中不能使用控制台配置。")


def _index_context(request, **overrides):
    context = {
        "current_user": request.user,
        "real_user": request.real_user,
        "is_impersonating": request.is_impersonating,
        "students": User.objects.filter(role=User.Role.STUDENT, is_active=True).order_by(
            "username"
        ),
        "classes": TeachingClass.objects.order_by("course", "name"),
        "create_student_form": CreateStudentForm(),
        "enroll_form": DirectEnrollForm(),
        "assign_form": DirectAssignForm(),
        "impersonate_form": ImpersonateForm(),
    }
    context.update(overrides)
    return context


@login_required
def index(request):
    _require_console(request)
    return render(request, "test_console/index.html", _index_context(request))


@login_required
@require_POST
def create_student(request):
    _require_configure(request)
    form = CreateStudentForm(request.POST)
    if form.is_valid():
        user = User.objects.create_user(
            username=form.cleaned_data["username"],
            password=form.cleaned_data["password"],
            role=User.Role.STUDENT,
        )
        audit(request, action="results", object_type="user", object_id=user.pk, outcome="success")
        return redirect("test_console:index")
    audit(request, action="results", object_type="user", object_id=0, outcome="invalid")
    return render(
        request,
        "test_console/index.html",
        _index_context(request, create_student_form=form),
    )


@login_required
@require_POST
def direct_enroll(request):
    _require_configure(request)
    form = DirectEnrollForm(request.POST)
    if form.is_valid():
        student = form.cleaned_data["student"]
        teaching_class = form.cleaned_data["teaching_class"]
        _, created = Enrollment.objects.get_or_create(
            teaching_class=teaching_class, student=student
        )
        outcome = "success" if created else "invalid"
        audit(
            request,
            action="results",
            object_type="user",
            object_id=student.pk,
            outcome=outcome,
        )
        return redirect("test_console:index")
    audit(request, action="results", object_type="user", object_id=0, outcome="invalid")
    return render(request, "test_console/index.html", _index_context(request, enroll_form=form))


@login_required
@require_POST
def direct_assign(request):
    _require_configure(request)
    form = DirectAssignForm(request.POST)
    if form.is_valid():
        enrollment = form.cleaned_data["enrollment"]
        group = form.cleaned_data["group"]
        error = assignment_error(enrollment, group)
        if error:
            form.add_error(None, error)
            audit(
                request,
                action="results",
                object_type="group",
                object_id=group.pk,
                outcome="invalid",
            )
        else:
            enrollment.group = group
            enrollment.save(update_fields=["group"])
            audit(
                request,
                action="results",
                object_type="group",
                object_id=group.pk,
                outcome="success",
            )
            return redirect("test_console:index")
    else:
        audit(request, action="results", object_type="group", object_id=0, outcome="invalid")
    return render(request, "test_console/index.html", _index_context(request, assign_form=form))


@login_required
@require_POST
def impersonate(request):
    _require_configure(request)
    form = ImpersonateForm(request.POST)
    if form.is_valid():
        target = form.cleaned_data["user"]
        request.session[IMPERSONATE_SESSION_KEY] = target.pk
        audit(
            request,
            action="impersonate",
            object_type="user",
            object_id=target.pk,
            outcome="success",
        )
        return redirect("test_console:index")
    return render(
        request, "test_console/index.html", _index_context(request, impersonate_form=form)
    )


@login_required
@require_POST
def exit_impersonation(request):
    request.session.pop(IMPERSONATE_SESSION_KEY, None)
    return redirect("test_console:index")
