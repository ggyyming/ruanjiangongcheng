from django import forms

from classroom.models import Enrollment, StudyGroup, TeachingClass, User


class CreateStudentForm(forms.Form):
    username = forms.CharField(label="用户名", max_length=150)
    password = forms.CharField(label="密码", widget=forms.PasswordInput, min_length=8)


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
            "student", "teaching_class"
        ).order_by("student__username")
        self.fields["group"].queryset = StudyGroup.objects.select_related(
            "teaching_class"
        ).order_by("teaching_class", "name")


class ImpersonateForm(forms.Form):
    user = forms.ModelChoiceField(queryset=User.objects.none(), label="切换为目标用户")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["user"].queryset = User.objects.filter(is_active=True).order_by("username")
