"""B 包：base.html 导航接入冒烟测试（私信入口、红点、静态资源与 CSRF 配置）。"""

from django.contrib.auth import get_user_model
from django.contrib.staticfiles import finders
from django.test import TestCase
from django.urls import reverse

User = get_user_model()


class NavigationSmokeTest(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username="普通用户", password="x123456")
        self.staff = User.objects.create_user(username="管理员", password="x123456", is_staff=True)

    def test_regular_user_pages_include_dm_entry(self):
        """普通用户页面：私信入口、红点占位、配置与 CSRF 表单齐全。"""
        self.client.force_login(self.user)
        resp = self.client.get(reverse("items:list"))
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, 'id="dm-link"')
        self.assertContains(resp, 'id="dm-badge"')
        self.assertContains(resp, 'id="dm-config"')
        self.assertContains(resp, 'id="dm-csrf"')
        self.assertContains(resp, "messaging/inbox.js")
        self.assertContains(resp, "messaging/inbox.css")
        # 列表路由未接入时入口不破坏页面（href 回退为 #）
        self.assertContains(resp, 'href="#"')

    def test_staff_pages_have_no_dm_entry(self):
        self.client.force_login(self.staff)
        resp = self.client.get(reverse("items:list"))
        self.assertNotContains(resp, 'id="dm-link"')
        self.assertNotContains(resp, "messaging/inbox.js")

    def test_anonymous_pages_have_no_dm_entry(self):
        resp = self.client.get(reverse("items:list"))
        self.assertNotContains(resp, 'id="dm-link"')
        self.assertNotContains(resp, "messaging/inbox.js")

    def test_other_regular_pages_include_dm_config(self):
        """任意普通用户页面（如借用列表）也带配置，保证全站轮询。"""
        self.client.force_login(self.user)
        resp = self.client.get(reverse("loans:list"))
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, 'id="dm-config"')

    def test_unread_urls_resolve(self):
        self.assertEqual(reverse("messaging:unread"), "/messages/unread/")
        self.assertEqual(reverse("messaging:read"), "/messages/read/")

    def test_sample_page_findable_by_staticfiles(self):
        """样例测试页经 staticfiles 查找器可访问（DEBUG 下由 runserver 提供）。"""
        self.assertIsNotNone(finders.find("messaging/sample/inbox-sample.html"))
        self.assertIsNotNone(finders.find("messaging/inbox.js"))
        self.assertIsNotNone(finders.find("messaging/inbox.css"))
