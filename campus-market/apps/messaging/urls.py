from django.urls import include, path

from . import views

app_name = "messaging"

urlpatterns = [
    path("", views.conversation_list, name="list"),
    path("items/<int:item_id>/", views.conversation_start, name="start"),
    path("<int:conversation_id>/", views.conversation_detail, name="detail"),
    path("", include("apps.messaging.read_urls")),
]
