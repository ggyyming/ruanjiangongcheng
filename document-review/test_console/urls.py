from django.urls import path

from test_console import views

app_name = "test_console"

urlpatterns = [
    path("", views.index, name="index"),
    path("exit/", views.exit_impersonation, name="exit"),
    path("students/new/", views.create_student, name="create_student"),
    path("enroll/", views.direct_enroll, name="enroll"),
    path("assign/", views.direct_assign, name="assign"),
    path("impersonate/", views.impersonate, name="impersonate"),
]
