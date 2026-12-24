"""预留核心流程的课堂检查；由 run_reserve_review.py 选择历史函数或当前函数。

依赖当前测试数据库与真实配套服务。历史版本只被测 reserve()，不启动历史工程。
"""

from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied, ValidationError
from django.test import TestCase

from apps.accounts.services import revoke_identity
from apps.catalog.models import Item
from apps.catalog.services import edit_item, offline_item, review_item
from apps.catalog.tests import approve, make_item
from apps.transfers.models import Application, Transfer, TransferLog
from apps.transfers.services import apply, reserve


class ReserveReview(TestCase):
    def setUp(self):
        users = get_user_model().objects
        self.owner = users.create_user(username="review-owner")
        self.buyer = users.create_user(username="review-buyer")
        self.other = users.create_user(username="review-other")
        self.admin = users.create_user(username="review-admin", is_staff=True)
        for user in (self.owner, self.buyer, self.other):
            approve(user)
        self.item = make_item(self.owner)
        self.application = apply(actor=self.buyer, item_id=self.item.pk)
        self.other_application = apply(actor=self.other, item_id=self.item.pk)

    def snapshot(self):
        return (
            list(Application.objects.order_by("pk").values()),
            list(Transfer.objects.order_by("pk").values()),
            list(TransferLog.objects.order_by("pk").values()),
            list(Item.objects.order_by("pk").values()),
        )

    def assert_rejected_without_changes(self):
        before = self.snapshot()
        with self.assertRaises(ValidationError):
            reserve(actor=self.owner, application_id=self.application.pk)
        self.assertEqual(self.snapshot(), before, "拒绝预留不能留下选中、关闭或下架等半笔数据")

    def test_valid_reservation_selects_one_and_closes_others(self):
        transfer = reserve(actor=self.owner, application_id=self.application.pk)
        self.application.refresh_from_db()
        self.other_application.refresh_from_db()
        self.item.refresh_from_db()
        self.assertEqual(self.application.status, Application.Status.SELECTED)
        self.assertEqual(self.other_application.status, Application.Status.CLOSED)
        self.assertEqual(transfer.status, Transfer.Status.RESERVED)
        self.assertEqual(transfer.recipient_id, self.buyer.pk)
        self.assertEqual(transfer.amount, self.item.price)
        self.assertEqual(self.item.display_status, Item.DisplayStatus.OFFLINE)
        self.assertEqual(TransferLog.objects.filter(action="reserve").count(), 1)

    def test_non_owner_cannot_reserve(self):
        before = self.snapshot()
        with self.assertRaises(PermissionDenied):
            reserve(actor=self.other, application_id=self.application.pk)
        self.assertEqual(self.snapshot(), before)

    def test_applicant_revoked_after_application_cannot_be_selected(self):
        revoke_identity(actor=self.admin, user_id=self.buyer.pk, reason="申请后认证撤销")
        self.assert_rejected_without_changes()

    def test_owner_revoked_after_application_cannot_reserve(self):
        revoke_identity(actor=self.admin, user_id=self.owner.pk, reason="申请后物主认证撤销")
        self.assert_rejected_without_changes()

    def test_offline_item_cannot_be_reserved(self):
        offline_item(owner=self.owner, item_id=self.item.pk)
        self.assert_rejected_without_changes()

    def test_edited_pending_review_item_cannot_be_reserved(self):
        edit_item(owner=self.owner, item_id=self.item.pk, description="申请后修改了物品信息")
        self.assert_rejected_without_changes()

    def test_changed_flow_type_cannot_reuse_old_sale_application(self):
        edit_item(
            owner=self.owner,
            item_id=self.item.pk,
            flow_type=Item.FlowType.GIFT,
            price=None,
        )
        review_item(actor=self.admin, item_id=self.item.pk, approve=True, reason="")
        self.assert_rejected_without_changes()

    def test_invalid_stored_price_cannot_create_transfer(self):
        # 服务边界检查：模拟历史导入等造成的不合法存量金额，不声称表单允许零售价。
        Item.objects.filter(pk=self.item.pk).update(price=0)
        self.assert_rejected_without_changes()

    def test_duplicate_reservation_is_rejected_without_changes(self):
        reserve(actor=self.owner, application_id=self.application.pk)
        self.assert_rejected_without_changes()

    def test_downstream_failure_rolls_back_application_and_transfer(self):
        with patch(
            "apps.catalog.services.change_availability",
            side_effect=ValidationError("模拟下架服务失败"),
        ):
            self.assert_rejected_without_changes()
