"""代操作中间件。

接在 Django 认证中间件之后：``request.real_user`` 恒为原登录者，
``request.user`` 为当前业务身份，``request.is_impersonating`` 表示是否处于代操作。
目标身份从会话读取，仅控制台写入该会话键，不信任浏览器传入的管理员或班级身份。
"""

from django.http import HttpResponse, HttpResponseForbidden

from classroom.models import User
from test_console import api

IMPERSONATE_SESSION_KEY = "test_console_impersonate_user_id"


class ImpersonationMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        request.real_user = request.user
        request.is_impersonating = False
        target_id = request.session.get(IMPERSONATE_SESSION_KEY)
        if target_id is not None:
            target = api.impersonation_targets().filter(pk=target_id).first()
            if not api.is_console_admin(request) or target is None:
                request.session.pop(IMPERSONATE_SESSION_KEY, None)
                if request.user.is_authenticated:
                    try:
                        api.audit(
                            request,
                            action="impersonate",
                            object_type="user",
                            object_id=target_id,
                            outcome="denied",
                            target_user=target or User.objects.filter(pk=target_id).first(),
                        )
                    except api.AuditUnavailable:
                        # Django 不保存 5xx 响应的会话，必须先清除失效的代操作。
                        return HttpResponseForbidden("代操作已失效，本次请求已拒绝，审计写入失败。")
                return HttpResponseForbidden("代操作已失效，本次请求已拒绝。请以本人身份重新访问。")
            request.user = target
            request.is_impersonating = True
        return self.get_response(request)

    def process_exception(self, request, exception):
        if isinstance(exception, api.AuditUnavailable):
            return HttpResponse("审计暂不可用，本次操作未完成，请稍后重试。", status=503)
