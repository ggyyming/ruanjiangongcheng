r"""课堂审查用例：原实现预期暴露四项失败，不修改正式业务代码。

在 campus-market 目录运行：
    .\.venv\Scripts\python.exe -B manage.py test output.quality_review.test_edit_item -v 2
测试使用 Django 临时测试数据库及自动清理的临时图片目录。
"""

from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied
from django.db import DatabaseError, transaction
from django.test import TransactionTestCase, override_settings

from apps.catalog.models import Item
from apps.catalog.services import edit_item
from apps.catalog.tests import approve, make_item
from apps.catalog.tests_views import make_image_upload


class EditItemConsistencyReview(TransactionTestCase):
    def setUp(self):
        media = TemporaryDirectory(prefix="catalog-quality-review-", dir=Path(__file__).parent)
        self.addCleanup(media.cleanup)
        override = override_settings(MEDIA_ROOT=media.name)
        override.enable()
        self.addCleanup(override.disable)
        self.media_root = Path(media.name)
        self.owner = get_user_model().objects.create_user(username="review-owner")
        approve(self.owner)
        self.item = make_item(self.owner)
        self.item.image.save("old.png", make_image_upload())
        self.old_name = self.item.image.name

    def files(self):
        return {
            p.relative_to(self.media_root).as_posix()
            for p in self.media_root.rglob("*")
            if p.is_file()
        }

    def test_normal_replace_requires_review_and_removes_old_file(self):
        result = edit_item(owner=self.owner, item_id=self.item.pk, image=make_image_upload())
        self.item.refresh_from_db()
        self.assertEqual(self.item.image.name, result.image.name)
        self.assertEqual(self.item.display_status, Item.DisplayStatus.PENDING)
        self.assertNotEqual(result.image.name, self.old_name)
        self.assertEqual(self.files(), {result.image.name})

    def test_normal_remove_requires_review(self):
        edit_item(owner=self.owner, item_id=self.item.pk, remove_image=True)
        self.item.refresh_from_db()
        self.assertFalse(self.item.image)
        self.assertEqual(self.item.display_status, Item.DisplayStatus.PENDING)
        self.assertEqual(self.files(), set())

    def test_no_upload_preserves_old_file(self):
        edit_item(owner=self.owner, item_id=self.item.pk, name="修改物品名称")
        self.item.refresh_from_db()
        self.assertEqual(self.item.image.name, self.old_name)
        self.assertEqual(self.files(), {self.old_name})

    def test_non_owner_rejected_without_side_effects(self):
        other = get_user_model().objects.create_user(username="review-other")
        with self.assertRaises(PermissionDenied):
            edit_item(owner=other, item_id=self.item.pk, remove_image=True)
        self.item.refresh_from_db()
        self.assertEqual(self.item.image.name, self.old_name)
        self.assertEqual(self.item.display_status, Item.DisplayStatus.AVAILABLE)
        self.assertEqual(self.files(), {self.old_name})

    def test_outer_rollback_after_remove_preserves_old_file(self):
        with self.assertRaisesMessage(RuntimeError, "模拟外层操作失败"):
            with transaction.atomic():
                edit_item(owner=self.owner, item_id=self.item.pk, remove_image=True)
                raise RuntimeError("模拟外层操作失败")
        self.item.refresh_from_db()
        self.assertEqual(self.item.image.name, self.old_name)
        self.assertEqual(self.item.display_status, Item.DisplayStatus.AVAILABLE)
        self.assertEqual(self.files(), {self.old_name}, "数据库恢复了旧引用，但旧文件已被删除")

    def test_outer_rollback_after_replace_preserves_old_file(self):
        with self.assertRaisesMessage(RuntimeError, "模拟外层操作失败"):
            with transaction.atomic():
                edit_item(owner=self.owner, item_id=self.item.pk, image=make_image_upload())
                raise RuntimeError("模拟外层操作失败")
        self.item.refresh_from_db()
        self.assertEqual(self.item.image.name, self.old_name)
        self.assertTrue(self.item.image.storage.exists(self.old_name), "回滚后旧图片丢失")

    def test_database_save_failure_leaves_no_new_file(self):
        with patch.object(Item, "save", side_effect=DatabaseError("模拟数据库保存失败")):
            with self.assertRaises(DatabaseError):
                edit_item(owner=self.owner, item_id=self.item.pk, image=make_image_upload())
        self.item.refresh_from_db()
        self.assertEqual(self.item.image.name, self.old_name)
        self.assertEqual(self.files(), {self.old_name}, "数据库保存失败后遗留了无引用的新图片")

    def test_outer_rollback_after_replace_leaves_no_new_file(self):
        with self.assertRaisesMessage(RuntimeError, "模拟外层操作失败"):
            with transaction.atomic():
                edit_item(owner=self.owner, item_id=self.item.pk, image=make_image_upload())
                raise RuntimeError("模拟外层操作失败")
        self.item.refresh_from_db()
        self.assertEqual(self.item.image.name, self.old_name)
        self.assertEqual(self.files() - {self.old_name}, set(), "外层回滚后遗留了无引用的新图片")
