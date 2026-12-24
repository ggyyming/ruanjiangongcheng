from django.urls import path


def unavailable(request, **kwargs):
    raise NotImplementedError("Test double: supply a real A module for integration.")


app_name = "submissions"
urlpatterns = [
    path("groups/<int:group_id>/upload/", unavailable, name="upload"),
    path("works/<int:work_id>/", unavailable, name="history"),
    path("versions/<int:version_id>/", unavailable, name="detail"),
    path("versions/<int:version_id>/download/", unavailable, name="download"),
]
