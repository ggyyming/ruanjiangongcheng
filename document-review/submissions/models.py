from django.conf import settings
from django.db import models

from .storage import new_stored_name, private_document_storage


def version_upload_path(instance, filename):
    return new_stored_name(instance.file_format)


class DocumentVersion(models.Model):
    class Format(models.TextChoices):
        MARKDOWN = "md", "Markdown"
        TEXT = "txt", "TXT"
        DOCX = "docx", "DOCX"
        PDF = "pdf", "PDF"

    work = models.ForeignKey("classroom.Work", on_delete=models.PROTECT, related_name="versions")
    number = models.PositiveIntegerField("版本号")
    segments = models.JSONField("提取片段", default=list)
    original = models.FileField(
        "原件", storage=private_document_storage, upload_to=version_upload_path, max_length=255
    )
    original_name = models.CharField("原始文件名", max_length=255)
    file_format = models.CharField("格式", max_length=4, choices=Format)
    encoding = models.CharField("文本编码", max_length=20, blank=True)
    no_text_pages = models.JSONField("无文本页", default=list, blank=True)
    submitted_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    submitted_at = models.DateTimeField("提交时间", auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["work", "number"], name="unique_version_number_per_work"
            ),
            models.CheckConstraint(
                condition=models.Q(number__gte=1), name="version_number_at_least_one"
            ),
        ]

    def __str__(self):
        return f"{self.work} · v{self.number}"
