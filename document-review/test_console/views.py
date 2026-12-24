"""工程测试控制台页面。

默认关闭：需在本机显式配置 ``TEST_CONSOLE_ENABLED`` 和 ``TEST_CONSOLE_ADMIN_IDS``。
管理员本人可创建学生、直接入班、分组和切换身份；代操作中只能使用目标账号
本来的业务权限，且禁止嵌套切换与控制台配置。
"""

from functools import wraps

from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.shortcuts import redirect, render
from django.views.decorators.http import require_POST

from classroom.models import Enrollment, TeachingClass, User
from classroom.services import assign_member
from test_console.api import audit, is_console_admin
from test_console.forms import (
    CreateStudentForm,
    DirectAssignForm,
    DirectEnrollForm,
    ImpersonateForm,
)
from test_console.middleware import IMPERSONATE_SESSION_KEY


def _require_console(request, *, configure=False):
    if not is_console_admin(request) or (configure and request.is_impersonating):
        audit(
            request,
            action=request.resolver_match.url_name,
            object_type="console",
            object_id=0,
            outcome="denied",
        )
        raise PermissionDenied("无权执行该控制台操作。")


def _configuration_action(view):
    @wraps(view)
    def authorized(request):
        _require_console(request, configure=True)
        return view(request)

    return authorized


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
@_configuration_action
@transaction.atomic
def create_student(request):
    form = CreateStudentForm(request.POST)
    if form.is_valid():
        user = User.objects.create_user(
            username=form.cleaned_data["username"],
            password=form.cleaned_data["password"],
            role=User.Role.STUDENT,
        )
        audit(
            request,
            action="create_student",
            target_user=user,
            object_type="user",
            object_id=user.pk,
            outcome="success",
        )
        return redirect("test_console:index")
    audit(request, action="create_student", object_type="user", object_id=0, outcome="invalid")
    return render(
        request,
        "test_console/index.html",
        _index_context(request, create_student_form=form),
    )


@login_required
@require_POST
@_configuration_action
@transaction.atomic
def direct_enroll(request):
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
            action="enroll",
            target_user=student,
            object_type="class",
            object_id=teaching_class.pk,
            outcome=outcome,
        )
        return redirect("test_console:index")
    audit(request, action="enroll", object_type="class", object_id=0, outcome="invalid")
    return render(request, "test_console/index.html", _index_context(request, enroll_form=form))


@login_required
@require_POST
@_configuration_action
@transaction.atomic
def direct_assign(request):
    form = DirectAssignForm(request.POST)
    if form.is_valid():
        enrollment = form.cleaned_data["enrollment"]
        group = form.cleaned_data["group"]
        error = assign_member(enrollment, group)
        audit(
            request,
            action="assign",
            target_user=enrollment.student,
            object_type="group",
            object_id=group.pk,
            outcome="invalid" if error else "success",
        )
        if not error:
            return redirect("test_console:index")
        form.add_error(None, error)
    else:
        audit(request, action="assign", object_type="group", object_id=0, outcome="invalid")
    return render(request, "test_console/index.html", _index_context(request, assign_form=form))


@login_required
@require_POST
@_configuration_action
def impersonate(request):
    form = ImpersonateForm(request.POST)
    if form.is_valid():
        target = form.cleaned_data["user"]
        audit(
            request,
            action="impersonate",
            target_user=target,
            object_type="user",
            object_id=target.pk,
            outcome="success",
        )
        request.session[IMPERSONATE_SESSION_KEY] = target.pk
        return redirect("test_console:index")
    audit(request, action="impersonate", object_type="user", object_id=0, outcome="invalid")
    return render(
        request, "test_console/index.html", _index_context(request, impersonate_form=form)
    )


@login_required
@require_POST
def exit_impersonation(request):
    _require_console(request)
    audit(
        request,
        action="exit",
        object_type="user",
        object_id=request.user.pk,
        outcome="success" if request.is_impersonating else "invalid",
    )
    request.session.pop(IMPERSONATE_SESSION_KEY, None)
    return redirect("test_console:index")
