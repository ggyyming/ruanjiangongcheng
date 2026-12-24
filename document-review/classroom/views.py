from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.db import IntegrityError, transaction
from django.db.models import F
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_http_methods, require_safe

from test_console.api import audit, is_console_admin

from .forms import AssignmentForm, ClassForm, GroupForm, JoinForm
from .models import Enrollment, StudyGroup, TeachingClass, User, Work
from .services import assign_member


@login_required
@require_safe
def class_list(request):
    if request.user.role == User.Role.ADMIN:
        if is_console_admin(request):
            return redirect("test_console:index")
        return render(request, "test_console/unavailable.html")
    if request.user.role == User.Role.TEACHER:
        classes = TeachingClass.objects.filter(teacher=request.user)
    elif request.user.role == User.Role.STUDENT:
        classes = TeachingClass.objects.filter(enrollment__student=request.user)
    else:
        raise PermissionDenied
    return render(request, "classroom/list.html", {"classes": classes.order_by("course", "name")})


@login_required
@require_http_methods(["GET", "POST"])
def create_class(request):
    if request.user.role != User.Role.TEACHER:
        raise PermissionDenied
    form = ClassForm(request.POST if request.method == "POST" else None)
    if request.method == "POST" and form.is_valid():
        try:
            with transaction.atomic():
                teaching_class = form.save(commit=False)
                teaching_class.teacher = request.user
                teaching_class.save()
                audit(
                    request,
                    action="create_class",
                    object_type="class",
                    object_id=teaching_class.pk,
                    outcome="success",
                )
        except IntegrityError:
            if not TeachingClass.objects.filter(**form.cleaned_data).exists():
                raise
            form.add_error(None, "此课程、学期和班级标识已存在。")
        else:
            return redirect("class-detail", class_id=teaching_class.pk)
    return render(request, "classroom/form.html", {"title": "创建教学班", "form": form})


@login_required
@require_http_methods(["GET", "POST"])
def join_class(request):
    if request.user.role != User.Role.STUDENT:
        raise PermissionDenied
    form = JoinForm(request.POST if request.method == "POST" else None)
    if request.method == "POST" and form.is_valid():
        teaching_class = TeachingClass.objects.filter(
            invite_code=form.cleaned_data["code"].lower()
        ).first()
        if teaching_class is None:
            form.add_error("code", "邀请码无效。")
        else:
            with transaction.atomic():
                Enrollment.objects.get_or_create(
                    teaching_class=teaching_class, student=request.user
                )
                audit(
                    request,
                    action="join",
                    object_type="class",
                    object_id=teaching_class.pk,
                    outcome="success",
                )
            return redirect("class-detail", class_id=teaching_class.pk)
    return render(request, "classroom/form.html", {"title": "加入教学班", "form": form})


def teacher_class(user, class_id):
    if user.role != User.Role.TEACHER:
        raise PermissionDenied
    return get_object_or_404(TeachingClass, pk=class_id, teacher=user)


@login_required
@require_safe
def class_detail(request, class_id):
    if request.user.role == User.Role.TEACHER:
        teaching_class = teacher_class(request.user, class_id)
        groups = teaching_class.studygroup_set.select_related("work").order_by("name")
        enrollments = teaching_class.enrollment_set.select_related("student", "group")
        context = {
            "teaching_class": teaching_class,
            "group_views": [group_view(group) for group in groups],
            "enrollments": enrollments.order_by("student__username"),
        }
        return render(request, "classroom/teacher.html", context)

    if request.user.role != User.Role.STUDENT:
        raise PermissionDenied
    enrollment = get_object_or_404(
        Enrollment.objects.select_related("teaching_class", "group__work"),
        teaching_class_id=class_id,
        student=request.user,
    )
    if enrollment.group and enrollment.group.teaching_class_id != class_id:
        raise PermissionDenied
    return render(request, "classroom/student.html", {"enrollment": enrollment})


@login_required
@require_http_methods(["GET", "POST"])
def create_group(request, class_id):
    teaching_class = teacher_class(request.user, class_id)
    form = GroupForm(request.POST if request.method == "POST" else None)
    if request.method == "POST" and form.is_valid():
        with transaction.atomic():
            group, created = StudyGroup.objects.get_or_create(
                teaching_class=teaching_class, name=form.cleaned_data["name"]
            )
            audit(
                request,
                action="create_group",
                object_type="group",
                object_id=group.pk,
                outcome="success" if created else "invalid",
            )
        if created:
            return redirect("class-detail", class_id=class_id)
        form.add_error("name", "本班已有同名小组。")
    return render(request, "classroom/form.html", {"title": "创建小组", "form": form})


@login_required
@require_http_methods(["GET", "POST"])
def assign_group(request, class_id, enrollment_id):
    teaching_class = teacher_class(request.user, class_id)
    groups = teaching_class.studygroup_set.order_by("name")
    with transaction.atomic():
        enrollment = get_object_or_404(
            teaching_class.enrollment_set.select_related("student", "group"), pk=enrollment_id
        )
        if enrollment.group and enrollment.group.teaching_class_id != class_id:
            raise PermissionDenied
        form = AssignmentForm(
            request.POST if request.method == "POST" else None,
            groups=groups,
            initial={"group": enrollment.group_id},
        )
        if request.method == "POST" and form.is_valid():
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
            if error:
                form.add_error("group", error)
            else:
                return redirect("class-detail", class_id=class_id)
    return render(
        request, "classroom/form.html", {"title": f"为 {enrollment.student} 分组", "form": form}
    )


@login_required
@require_safe
def work_detail(request, work_id):
    works = Work.objects.select_related("group__teaching_class")
    if request.user.role == User.Role.TEACHER:
        works = works.filter(group__teaching_class__teacher=request.user)
    elif request.user.role == User.Role.STUDENT:
        works = works.filter(
            group__enrollment__student=request.user,
            group__enrollment__teaching_class=F("group__teaching_class"),
        )
    else:
        raise PermissionDenied
    work = get_object_or_404(works, pk=work_id)
    latest = work.versions.only("id", "number").order_by("-number").first()
    return render(request, "classroom/work.html", {"work": work, "latest": latest})


def group_view(group):
    """构建班级总览中每个小组的展示数据（最新版本与审查摘要）。

    ``submissions`` 与 ``reviews`` 由 A、B 提供，本函数仅在负责教师访问
    已提交组时调用；未提交组不查询版本或摘要。
    """
    view = {"group": group, "latest": None, "summary": None}
    work = getattr(group, "work", None)
    if work is not None:
        from reviews import services as review_services
        from submissions.models import DocumentVersion

        view["latest"] = (
            DocumentVersion.objects.filter(work_id=work.id)
            .only("id", "number")
            .order_by("-number")
            .first()
        )
        view["summary"] = review_services.review_summary(work_id=work.id)
    return view
