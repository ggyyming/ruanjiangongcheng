from pathlib import Path
from uuid import uuid4

from django.conf import settings
from django.core.files.storage import FileSystemStorage
from django.utils.deconstruct import deconstructible


def storage_root():
    configured = getattr(settings, "SUBMISSIONS_STORAGE_ROOT", None)
    if configured:
        return Path(configured)
    return Path(settings.BASE_DIR) / "var" / "submissions"


def new_stored_name(file_format):
    return f"documents/{uuid4().hex}.{file_format}"


@deconstructible
class PrivateDocumentStorage(FileSystemStorage):
    """Local storage without a public base URL; files are only served by the download view."""

    def __init__(self):
        super().__init__(location=None, base_url=None)

    @property
    def base_location(self):
        return str(storage_root())

    @property
    def location(self):
        return str(storage_root())

    def url(self, name):
        raise NotImplementedError("原件不提供公共地址，请使用受权限检查的下载入口。")


private_document_storage = PrivateDocumentStorage()
