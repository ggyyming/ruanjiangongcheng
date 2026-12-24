import shutil
import tempfile
from contextlib import ExitStack, contextmanager
from io import BytesIO
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from zipfile import ZIP_STORED, ZipFile, ZipInfo

from django.test import override_settings
from docx import Document
from pypdf import PdfReader, PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

from classroom.models import Enrollment, StudyGroup, TeachingClass, User


def build_classroom():
    teacher = User.objects.create_user("teacher", role=User.Role.TEACHER)
    other_teacher = User.objects.create_user("other-teacher", role=User.Role.TEACHER)
    student = User.objects.create_user("student", role=User.Role.STUDENT)
    teammate = User.objects.create_user("teammate", role=User.Role.STUDENT)
    other_group_student = User.objects.create_user("other-group", role=User.Role.STUDENT)
    waiting_student = User.objects.create_user("waiting", role=User.Role.STUDENT)
    foreign_student = User.objects.create_user("foreign", role=User.Role.STUDENT)
    teaching_class = TeachingClass.objects.create(
        course="软件工程", term="2026 秋", name="一班", teacher=teacher
    )
    other_class = TeachingClass.objects.create(
        course="软件工程", term="2026 秋", name="二班", teacher=other_teacher
    )
    group = StudyGroup.objects.create(teaching_class=teaching_class, name="一组")
    other_group = StudyGroup.objects.create(teaching_class=teaching_class, name="二组")
    foreign_group = StudyGroup.objects.create(teaching_class=other_class, name="别班组")
    member = Enrollment.objects.create(teaching_class=teaching_class, student=student, group=group)
    teammate_enrollment = Enrollment.objects.create(
        teaching_class=teaching_class, student=teammate, group=group
    )
    other_enrollment = Enrollment.objects.create(
        teaching_class=teaching_class, student=other_group_student, group=other_group
    )
    waiting = Enrollment.objects.create(teaching_class=teaching_class, student=waiting_student)
    foreign = Enrollment.objects.create(
        teaching_class=other_class, student=foreign_student, group=foreign_group
    )
    return SimpleNamespace(
        teacher=teacher,
        other_teacher=other_teacher,
        student=student,
        teammate=teammate,
        other_group_student=other_group_student,
        waiting_student=waiting_student,
        foreign_student=foreign_student,
        teaching_class=teaching_class,
        other_class=other_class,
        group=group,
        other_group=other_group,
        foreign_group=foreign_group,
        member=member,
        teammate_enrollment=teammate_enrollment,
        other_enrollment=other_enrollment,
        waiting=waiting,
        foreign=foreign,
    )


def model_can_submit(user, group):
    return Enrollment.objects.filter(
        teaching_class_id=group.teaching_class_id, student=user, group_id=group.pk
    ).exists()


def model_can_read(user, work):
    if user.role == User.Role.TEACHER:
        return work.group.teaching_class.teacher_id == user.pk
    if user.role == User.Role.STUDENT:
        return Enrollment.objects.filter(
            teaching_class_id=work.group.teaching_class_id,
            student=user,
            group_id=work.group_id,
        ).exists()
    return False


@contextmanager
def peer_stubs(
    *,
    can_submit=True,
    can_read=True,
    audit=None,
    start_review=None,
    review_status="pending",
):
    calls = {"audit": [], "reviews": []}

    def submit(user, group):
        return can_submit(user, group) if callable(can_submit) else can_submit

    def read(user, work):
        return can_read(user, work) if callable(can_read) else can_read

    def audit_fn(request, *, action, object_type, object_id, outcome):
        calls["audit"].append(
            {
                "request": request,
                "action": action,
                "object_type": object_type,
                "object_id": object_id,
                "outcome": outcome,
            }
        )
        if audit is not None:
            return audit(
                request,
                action=action,
                object_type=object_type,
                object_id=object_id,
                outcome=outcome,
            )

    def start_fn(version_id):
        calls["reviews"].append(version_id)
        if start_review is not None:
            return start_review(version_id)

    def status_fn(version_id):
        if callable(review_status):
            return review_status(version_id)
        return review_status

    with ExitStack() as stack:
        stack.enter_context(patch("test_console.api.can_submit", new=submit))
        stack.enter_context(patch("test_console.api.can_read", new=read))
        stack.enter_context(patch("test_console.api.audit", new=audit_fn))
        stack.enter_context(patch("reviews.services.start_review", new=start_fn))
        stack.enter_context(patch("reviews.services.review_status", new=status_fn))
        yield calls


class TempStorageMixin:
    @classmethod
    def setUpClass(cls):
        cls._storage_dir = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        cls._storage_override = override_settings(SUBMISSIONS_STORAGE_ROOT=cls._storage_dir.name)
        cls._storage_override.enable()
        try:
            super().setUpClass()
        except Exception:
            cls._storage_override.disable()
            cls._storage_dir.cleanup()
            raise

    @classmethod
    def tearDownClass(cls):
        try:
            super().tearDownClass()
        finally:
            cls._storage_override.disable()
            cls._storage_dir.cleanup()

    def setUp(self):
        super().setUp()
        root = Path(self._storage_dir.name)
        shutil.rmtree(root, ignore_errors=True)
        root.mkdir(parents=True, exist_ok=True)

    def stored_files(self):
        return sorted(path for path in Path(self._storage_dir.name).rglob("*") if path.is_file())


def make_docx(blocks):
    document = Document()
    for kind, value in blocks:
        if kind == "p":
            document.add_paragraph(value)
        elif kind == "table":
            width = max((len(row) for row in value), default=1)
            table = document.add_table(rows=len(value), cols=width)
            for row_number, row in enumerate(value):
                for column_number, text in enumerate(row):
                    table.cell(row_number, column_number).text = text
    output = BytesIO()
    document.save(output)
    return output.getvalue()


def zip_bytes(entries):
    output = BytesIO()
    with ZipFile(output, "w") as archive:
        for name, data in entries.items():
            archive.writestr(name, data)
    return output.getvalue()


def _docx_with_padding(base, padding_length):
    payload = (
        '<?xml version="1.0"?><p:padding xmlns:p="urn:padding">'
        + ("a" * padding_length)
        + "</p:padding>"
    ).encode()
    output = BytesIO()
    with ZipFile(BytesIO(base)) as source, ZipFile(output, "w") as target:
        for info in source.infolist():
            target.writestr(info, source.read(info.filename))
        padding_info = ZipInfo("word/padding.xml")
        padding_info.compress_type = ZIP_STORED
        padding_info.external_attr = 0o600 << 16
        target.writestr(padding_info, payload)
    return output.getvalue()


def make_docx_at_size(paragraph, target_size):
    base = make_docx([("p", paragraph)])
    padding_length = 0
    for _ in range(8):
        data = _docx_with_padding(base, padding_length)
        difference = target_size - len(data)
        if difference == 0:
            return data
        padding_length = max(0, padding_length + difference)
    raise AssertionError("无法生成指定大小的 DOCX 测试件。")


def make_pdf(pages, padding=0):
    writer = PdfWriter()
    font = DictionaryObject(
        {
            NameObject("/Type"): NameObject("/Font"),
            NameObject("/Subtype"): NameObject("/Type1"),
            NameObject("/BaseFont"): NameObject("/Helvetica"),
        }
    )
    font_ref = writer._add_object(font)
    for lines in pages:
        page = writer.add_blank_page(width=612, height=792)
        if not lines:
            continue
        page[NameObject("/Resources")] = DictionaryObject(
            {NameObject("/Font"): DictionaryObject({NameObject("/F1"): font_ref})}
        )
        content = ["BT", "/F1 12 Tf", "72 720 Td"]
        for line in lines:
            escaped = line.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
            content.extend([f"({escaped}) Tj", "0 -16 Td"])
        content.append("ET")
        stream = DecodedStreamObject()
        stream.set_data("\n".join(content).encode("ascii"))
        page[NameObject("/Contents")] = writer._add_object(stream)
    if padding:
        writer.add_metadata({"/Comment": "a" * padding})
    output = BytesIO()
    writer.write(output)
    return output.getvalue()


def make_pdf_at_size(pages, target_size):
    padding = 0
    for _ in range(8):
        data = make_pdf(pages, padding=padding)
        difference = target_size - len(data)
        if difference == 0:
            return data
        padding = max(0, padding + difference)
    raise AssertionError("无法生成指定大小的 PDF 测试件。")


def make_encrypted_pdf(pages, password="secret"):
    writer = PdfWriter()
    writer.append(PdfReader(BytesIO(make_pdf(pages))))
    writer.encrypt(password)
    output = BytesIO()
    writer.write(output)
    return output.getvalue()
