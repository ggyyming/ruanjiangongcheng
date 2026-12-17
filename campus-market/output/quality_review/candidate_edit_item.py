"""AI 修改示例，供课堂评审；未接入正式业务，仅修复旧图提前删除。

此示例仍会在事务失败时遗留新图片，不能作为完整一致性修复直接验收。
"""

import logging

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction

from apps.catalog.models import Item
from apps.catalog.services import require_manageable_item

logger = logging.getLogger(__name__)


@transaction.atomic
def edit_item(*, owner, item_id: int, image=None, remove_image: bool = False, **fields) -> Item:
    """仅物主可修改，修改后重新审核；最外层事务提交后才删除旧图片。"""
    item = Item.objects.select_for_update().filter(id=item_id).first()
    if item is None:
        raise ValidationError("物品不存在")
    if item.owner_id != owner.id:
        raise PermissionDenied("只能修改本人发布的物品")
    require_manageable_item(item)
    old_name = item.image.name if item.image else None
    for key, value in fields.items():
        setattr(item, key, value)
    if remove_image:
        item.image = None
    elif image is not None:
        # ponytail: 新图写入不随数据库回滚；完整清理需另行设计失败补偿及文件对账。
        item.image.save(image.name, image, save=False)
    item.display_status = Item.DisplayStatus.PENDING
    item.review_reason = ""
    item.save()
    if old_name and item.image.name != old_name:
        storage = item.image.storage

        def delete_old_image():
            try:
                storage.delete(old_name)
            except FileNotFoundError:
                pass  # 目标已不存在，符合删除后的状态。
            except OSError:
                # 数据库已经提交，记录清理失败，不能再把编辑结果当作已回滚。
                logger.exception("物品 %s 的旧图片清理失败", item_id)

        transaction.on_commit(delete_old_image)
    return item
