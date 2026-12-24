from django.urls import path

from . import views

app_name = "ai_review"
urlpatterns = [path("works/<int:work_id>/", views.work_review, name="work")]
