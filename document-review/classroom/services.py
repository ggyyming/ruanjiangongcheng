"""班级与分组的公共业务校验，教师页面与控制台共用同一套检查。"""

from django.db import transaction

from classroom.models import Enrollment, StudyGroup, Work


def assignment_error(enrollment, group):
    """检查能否把该成员分到该组。返回错误消息，``None`` 表示允许。

    规则：不能跨班分组；已有作品（含原组与目标组）时成员名单锁定。
    """
    if group.teaching_class_id != enrollment.teaching_class_id:
        return "不能跨班分组。"
    if enrollment.group_id == group.pk:
        return None
    if Work.objects.filter(group_id__in=[enrollment.group_id, group.pk]).exists():
        return "已提交作品的小组成员名单已锁定。"
    return None


@transaction.atomic
def assign_member(enrollment, group):
    """SQLite IMMEDIATE 与首次提交互斥。事务内按班级重新读取双方。"""
    current = (
        Enrollment.objects.select_for_update()
        .select_related("group")
        .get(pk=enrollment.pk, teaching_class_id=enrollment.teaching_class_id)
    )
    target = StudyGroup.objects.select_for_update().get(pk=group.pk)
    if current.group and current.group.teaching_class_id != current.teaching_class_id:
        return "不能跨班分组。"
    error = assignment_error(current, target)
    if not error and current.group_id != target.pk:
        current.group = target
        current.save(update_fields=["group"])
    return error
