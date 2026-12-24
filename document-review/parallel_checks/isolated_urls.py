from django.urls import include, path

from config.urls import urlpatterns as classroom_urls

urlpatterns = [
    *classroom_urls,
    path("submissions/", include("submissions.urls")),
    path("reviews/", include("reviews.urls")),
    path("test-console/", include("test_console.urls")),
]
