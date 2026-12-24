from django.urls import path


def unavailable(request, **kwargs):
    raise NotImplementedError("Test double: supply a real B module for integration.")


app_name = "reviews"
urlpatterns = [
    path("versions/<int:version_id>/", unavailable, name="detail"),
    path("versions/<int:version_id>/retry/", unavailable, name="retry"),
    path("issues/<int:issue_id>/decide/", unavailable, name="decide"),
    path("issues/<int:issue_id>/resolve/", unavailable, name="resolve"),
]
