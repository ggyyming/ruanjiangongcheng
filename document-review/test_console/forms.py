from django import forms
from django.contrib.auth.forms import UsernameField

from classroom.models import Enrollment, StudyGroup, TeachingClass, User
from test_console.api import impersonation_targets


class CreateAccountForm(forms.Form):
    username = UsernameField(
        label="用户名", max_length=150, validators=User._meta.get_field("username").validators
    )
    password = forms.CharField(
        label="初始密码",
        widget=forms.PasswordInput(attrs={"autocomplete": "new-password"}),
        min_length=8,
        strip=False,
        help_text="至少 8 个字符",
    )

    def clean_username(self):
        username = self.cleaned_data["username"]
        if User.objects.filter(username=username).exists():
            raise forms.ValidationError("用户名已存在。")
        return username


class DirectEnrollForm(forms.Form):
    student = forms.ModelChoiceField(queryset=User.objects.none(), label="学生")
    teaching_class = forms.ModelChoiceField(queryset=TeachingClass.objects.none(), label="教学班")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["student"].queryset = User.objects.filter(
            role=User.Role.STUDENT, is_active=True
        ).order_by("username")
        self.fields["teaching_class"].queryset = TeachingClass.objects.order_by("course", "name")


class DirectAssignForm(forms.Form):
    enrollment = forms.ModelChoiceField(queryset=Enrollment.objects.none(), label="班级成员")
    group = forms.ModelChoiceField(queryset=StudyGroup.objects.none(), label="小组")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["enrollment"].queryset = Enrollment.objects.select_related(
            "student", "teaching_class", "group"
        ).order_by("student__username")
        self.fields["group"].queryset = StudyGroup.objects.select_related(
            "teaching_class"
        ).order_by("teaching_class", "name")

        self.fields["enrollment"].label_from_instance = lambda e: (
            f"{e.teaching_class} · {e.student} · {e.group or '待分组'}"
        )
        self.fields["group"].label_from_instance = lambda g: f"{g.teaching_class} · {g.name}"


class ImpersonateForm(forms.Form):
    user = forms.ModelChoiceField(queryset=User.objects.none(), label="切换为目标用户")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["user"].queryset = impersonation_targets().order_by("role", "username")
        self.fields["user"].label_from_instance = lambda u: f"{u.get_role_display()} · {u.username}"
