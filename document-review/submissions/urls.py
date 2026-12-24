from django.urls import path

from . import views

app_name = "submissions"
urlpatterns = [
    path("groups/<int:group_id>/upload/", views.upload, name="upload"),
    path("works/<int:work_id>/", views.history, name="history"),
    path("versions/<int:version_id>/", views.detail, name="detail"),
    path("versions/<int:version_id>/download/", views.download, name="download"),
]
