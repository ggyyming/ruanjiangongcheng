"""测试工厂（B 包）：使用 A 提供的 submissions.testing 替身创建版本，不调用 A 的服务。"""

from django.contrib.auth import get_user_model

from classroom.models import StudyGroup, TeachingClass, Work
from submissions.testing import create_test_version

User = get_user_model()


def make_teacher(username="teacher"):
    return User.objects.create_user(username, role=User.Role.TEACHER)


def make_student(username="student"):
    return User.objects.create_user(username, role=User.Role.STUDENT)


def make_class(teacher, name="一班"):
    return TeachingClass.objects.create(
        course="软件工程", term="2026 秋", name=name, teacher=teacher
    )


def make_work(teaching_class, group_name="一组", title="需求规格说明书"):
    group = StudyGroup.objects.create(teaching_class=teaching_class, name=group_name)
    return Work.objects.create(group=group, title=title)


def make_version(work, number=1, segments=None):
    if segments is None:
        segments = [seg(1, "第 1 行", "示例内容")]
    return create_test_version(work, number, segments)


def seg(index, location, text):
    return {"index": index, "location": location, "text": text}


def texts_to_segments(texts):
    return [seg(i + 1, f"第 {i + 1} 行", text) for i, text in enumerate(texts)]
