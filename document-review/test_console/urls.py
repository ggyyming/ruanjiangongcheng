from django.urls import path

from classroom.models import User
from test_console import views

app_name = "test_console"

urlpatterns = [
    path("", views.index, name="index"),
    path("exit/", views.exit_impersonation, name="exit"),
    path("students/new/", views.create_account, {"role": User.Role.STUDENT}, name="create_student"),
    path("teachers/new/", views.create_account, {"role": User.Role.TEACHER}, name="create_teacher"),
    path("accounts/<int:user_id>/disable/", views.set_active, {"active": False}, name="disable"),
    path("accounts/<int:user_id>/enable/", views.set_active, {"active": True}, name="enable"),
    path("enroll/", views.direct_enroll, name="enroll"),
    path("assign/", views.direct_assign, name="assign"),
    path("impersonate/", views.impersonate, name="impersonate"),
]
