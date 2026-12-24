"""代操作中间件。

接在 Django 认证中间件之后：``request.real_user`` 恒为原登录者，
``request.user`` 为当前业务身份，``request.is_impersonating`` 表示是否处于代操作。
目标身份从会话读取，仅控制台写入该会话键，不信任浏览器传入的管理员或班级身份。
"""

from classroom.models import User

IMPERSONATE_SESSION_KEY = "test_console_impersonate_user_id"


class ImpersonationMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        request.real_user = request.user
        request.is_impersonating = False
        target_id = request.session.get(IMPERSONATE_SESSION_KEY)
        if request.user.is_authenticated and target_id:
            target = User.objects.filter(pk=target_id, is_active=True).first()
            if target is not None:
                request.user = target
                request.is_impersonating = True
        return self.get_response(request)
