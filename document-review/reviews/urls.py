from django.urls import path

from . import views

app_name = "reviews"

urlpatterns = [
    path("versions/<int:version_id>/", views.detail, name="detail"),
    path("versions/<int:version_id>/retry/", views.retry, name="retry"),
    path("issues/<int:issue_id>/decide/", views.decide, name="decide"),
    path("issues/<int:issue_id>/resolve/", views.resolve, name="resolve"),
]
