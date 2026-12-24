"""B 包：私信未读统计与已读提交接口（由 messaging 命名空间以空前缀包含）。"""

from django.urls import path

from . import read_views

urlpatterns = [
    path("unread/", read_views.unread, name="unread"),
    path("read/", read_views.read, name="read"),
]
