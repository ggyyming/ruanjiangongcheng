from django.urls import path


def unavailable(request):
    raise NotImplementedError("Test double: supply a real C module for integration.")


app_name = "test_console"
urlpatterns = [
    path("", unavailable, name="index"),
    path("exit/", unavailable, name="exit"),
]
