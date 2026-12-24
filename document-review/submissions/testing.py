from classroom.models import Enrollment

from .models import DocumentVersion


def create_test_version(work, number, segments):
    """Create a version for peer tests without writing an original or starting a review."""
    member = (
        Enrollment.objects.filter(
            teaching_class_id=work.group.teaching_class_id, group_id=work.group_id
        )
        .select_related("student")
        .first()
    )
    submitted_by = member.student if member else work.group.teaching_class.teacher
    return DocumentVersion.objects.create(
        work=work,
        number=number,
        segments=list(segments),
        original="",
        original_name="test.txt",
        file_format=DocumentVersion.Format.TEXT,
        encoding="utf-8",
        no_text_pages=[],
        submitted_by=submitted_by,
    )
