from django.db import models


class DocumentVersion(models.Model):
    work = models.ForeignKey("classroom.Work", on_delete=models.PROTECT)
    number = models.PositiveIntegerField()
    segments = models.JSONField()
