"""班级与分组的公共业务校验，教师页面与控制台共用同一套检查。"""

from classroom.models import Work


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
