from django.urls import path

from . import views
from .standards import standards

app_name = "reviews"

urlpatterns = [
    path("standards/", standards, name="standards"),
    path("versions/<int:version_id>/standard/", views.change_standard, name="change_standard"),
    path("versions/<int:version_id>/", views.detail, name="detail"),
    path("versions/<int:version_id>/retry/", views.retry, name="retry"),
    path("issues/<int:issue_id>/decide/", views.decide, name="decide"),
    path("issues/<int:issue_id>/resolve/", views.resolve, name="resolve"),
]
