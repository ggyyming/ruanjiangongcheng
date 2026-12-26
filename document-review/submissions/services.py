import logging
from pathlib import PurePosixPath

from django.core.exceptions import ValidationError
from django.core.files.base import ContentFile
from django.db import transaction
from django.db.models import Max

from classroom.models import Enrollment, StudyGroup, Work
from reviews import services as review_services
from reviews.profiles import profile
from test_console import api as console_api

from .models import DocumentVersion
from .parsing import InvalidSubmission, parse_document
from .storage import new_stored_name, private_document_storage

logger = logging.getLogger(__name__)


class SubmissionNotAllowed(Exception):
    pass


def _work_title(original_name):
    stem = PurePosixPath(original_name).stem.strip()
    return (stem or "未命名作品")[:160]


def _trigger_review(version_id):
    try:
        review_services.start_review(version_id)
    except Exception:
        logger.exception("审查启动失败，已保留版本 %s。", version_id)
        review_services.record_start_failure(version_id)


def submit_version(user, group, raw_name, data, *, request=None):
    """Validate, parse and persist one version, creating its Work on first valid upload."""
    parsed = parse_document(raw_name, data)
    stored_name = None
    try:
        with transaction.atomic(durable=True):
            try:
                locked_group = (
                    StudyGroup.objects.select_for_update()
                    .select_related("teaching_class")
                    .get(pk=group.pk)
                )
            except StudyGroup.DoesNotExist:
                raise SubmissionNotAllowed from None

            is_member = Enrollment.objects.filter(
                teaching_class_id=locked_group.teaching_class_id,
                student=user,
                group_id=locked_group.pk,
            ).exists()
            if not is_member or not console_api.can_submit(user, locked_group):
                raise SubmissionNotAllowed

            choice = request.POST.get("standard", "auto") if request is not None else "auto"
            try:
                spec = profile(parsed.segments, choice, locked_group.teaching_class)
            except ValidationError as exc:
                raise InvalidSubmission(exc.messages[0]) from exc
            work = Work.objects.select_for_update().filter(group_id=locked_group.pk).first()
            if work is None:
                work = Work.objects.create(
                    group=locked_group, title=_work_title(parsed.original_name)
                )
                number = 1
            else:
                latest = (
                    DocumentVersion.objects.filter(work_id=work.pk).aggregate(latest=Max("number"))[
                        "latest"
                    ]
                    or 0
                )
                number = latest + 1

            stored_name = private_document_storage.save(
                new_stored_name(parsed.file_format), ContentFile(data)
            )
            version = DocumentVersion.objects.create(
                work=work,
                number=number,
                segments=parsed.segments,
                original=stored_name,
                original_name=parsed.original_name,
                file_format=parsed.file_format,
                encoding=parsed.encoding,
                no_text_pages=parsed.no_text_pages,
                submitted_by=user,
            )
            review_services.queue_review(version, spec)
            version_id = version.pk
            if request is not None:
                console_api.audit(
                    request,
                    action="upload",
                    object_type="version",
                    object_id=version_id,
                    outcome="success",
                )
            # 回调在提交后执行，故障不能触发原件清理。
            transaction.on_commit(lambda: _trigger_review(version_id), robust=True)
    except Exception:
        if stored_name:
            try:
                private_document_storage.delete(stored_name)
            except Exception:
                logger.exception("清理提交失败后的原件 %s 时出错。", stored_name)
        raise
    return version
