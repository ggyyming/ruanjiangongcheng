from django import forms
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_http_methods

from classroom.models import TeachingClass, User
from submissions.parsing import MAX_FILE_SIZE, InvalidSubmission, parse_document
from test_console import api

from .models import ClassTemplate, Standard
from .profiles import choices, heading, is_heading, selected


class StandardForm(forms.Form):
    course = forms.ModelChoiceField(TeachingClass.objects.none(), label="适用班级")
    name = forms.CharField(label="模板名称", max_length=60)
    sections = forms.CharField(
        label="必需章节（每行一个标题）",
        max_length=1500,
        widget=forms.Textarea(attrs={"rows": 7, "placeholder": "项目背景\n实施过程\n验证结果"}),
    )

    def __init__(self, *args, teacher, **kwargs):
        super().__init__(*args, **kwargs)
        if teacher:
            self.fields["course"].queryset = TeachingClass.objects.filter(teacher=teacher)
        else:
            del self.fields["course"]

    def clean_sections(self):
        names = list(
            dict.fromkeys(
                heading(s) for s in self.cleaned_data["sections"].splitlines() if heading(s)
            )
        )
        if not names or len(names) > 20 or any(len(n) > 60 for n in names):
            raise forms.ValidationError("请输入 1 至 20 个标题，每个不超过 60 字。")
        return names


@login_required
@require_http_methods(["GET", "POST"])
@transaction.atomic
def standards(request):
    user = request.user
    if request.is_impersonating or request.real_user != user:
        raise PermissionDenied
    if api.is_console_admin(request):
        teacher = None
        items = Standard.objects.filter(course=None)
    elif user.role == User.Role.TEACHER:
        teacher = user
        items = Standard.objects.filter(course__teacher=user)
    else:
        raise PermissionDenied

    initial = {}
    notice = ""
    if request.method == "POST" and "retire" in request.POST:
        value = request.POST["retire"]
        if not value.isdecimal() or len(value) > 18:
            raise PermissionDenied
        item = get_object_or_404(items, pk=int(value), active=True)
        ClassTemplate.objects.filter(standard=item).delete()
        item.active = False
        item.save(update_fields=["active"])
        api.audit(
            request, action="retire", object_type="standard", object_id=item.pk, outcome="success"
        )
        return redirect("reviews:standards")
    if request.method == "POST" and "default_course" in request.POST:
        value = request.POST["default_course"]
        if not teacher or not value.isdecimal() or len(value) > 18:
            raise PermissionDenied
        course = get_object_or_404(TeachingClass, pk=int(value), teacher=teacher)
        try:
            standard = selected(course, request.POST.get("standard", ""))
        except ValidationError as exc:
            raise PermissionDenied from exc
        if standard:
            ClassTemplate.objects.update_or_create(course=course, defaults={"standard": standard})
        else:
            ClassTemplate.objects.filter(course=course).delete()
        api.audit(
            request,
            action="default_template",
            object_type="class",
            object_id=course.pk,
            outcome="success",
        )
        return redirect("reviews:standards")
    importing = request.method == "POST" and "import" in request.POST
    if importing:
        upload = request.FILES.get("source")
        try:
            if not upload or upload.size > MAX_FILE_SIZE:
                raise InvalidSubmission("请选择一份不超过 20 MiB 的文档。")
            segments = parse_document(upload.name, upload.read(MAX_FILE_SIZE + 1)).segments
            titles = list(
                dict.fromkeys(
                    heading(s["text"])
                    for s in segments
                    if is_heading(s) and 0 < len(heading(s["text"])) <= 60
                )
            )
            initial = {"sections": "\n".join(titles[:20])}
            notice = f"识别到 {len(titles)} 个标题，预填前 20 个。请核对后发布。"
        except InvalidSubmission as exc:
            notice = str(exc)
    form = StandardForm(
        request.POST if request.method == "POST" and not importing else None,
        initial=initial,
        teacher=teacher,
    )
    if form.is_valid():
        item = Standard.objects.create(author=user, **form.cleaned_data)
        if teacher and request.POST.get("make_default"):
            ClassTemplate.objects.update_or_create(course=item.course, defaults={"standard": item})
        api.audit(
            request, action="publish", object_type="standard", object_id=item.pk, outcome="success"
        )
        return redirect("reviews:standards")
    return render(
        request,
        "reviews/standards.html",
        {
            "form": form,
            "public": teacher is None,
            "defaults": [
                (
                    c,
                    choices(c),
                    f"custom-{c.classtemplate.standard_id}"
                    if hasattr(c, "classtemplate")
                    else "general",
                )
                for c in TeachingClass.objects.filter(teacher=teacher).select_related(
                    "classtemplate"
                )
            ]
            if teacher
            else [],
            "items": items.select_related("course").order_by("-active", "-pk"),
            "notice": notice,
        },
    )
