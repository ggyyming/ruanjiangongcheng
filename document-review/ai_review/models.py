from django.conf import settings
from django.db import models


class Review(models.Model):
    version = models.ForeignKey("submissions.DocumentVersion", on_delete=models.PROTECT)
    teacher = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    confirmation = models.UUIDField(unique=True)
    created_at = models.DateTimeField(auto_now_add=True)
    requested_model = models.CharField(max_length=100)
    returned_model = models.CharField(max_length=200, blank=True)
    issues = models.JSONField(null=True)
    error = models.CharField(max_length=250, blank=True)
