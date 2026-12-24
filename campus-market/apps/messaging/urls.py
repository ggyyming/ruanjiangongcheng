from django.urls import include, path

from . import views

app_name = "messaging"

urlpatterns = [
    path("", views.conversation_list, name="list"),
    path("personal/", views.personal_start, name="personal"),
    path("consultations/", views.conversation_list, {"consultations": True}, name="consultations"),
    path("items/<int:item_id>/", views.conversation_start, name="start"),
    path("<int:conversation_id>/", views.conversation_detail, name="detail"),
    path("", include("apps.messaging.read_urls")),
]
