"""向模板提供代操作与控制台状态。

由集成者在 ``TEMPLATES`` 的 ``context_processors`` 中注册
``test_console.context_processors.console``；未注册时模板中对应变量为空，不影响渲染。
"""

from test_console.views import is_console_admin


def console(request):
    real_user = getattr(request, "real_user", request.user)
    return {
        "is_impersonating": getattr(request, "is_impersonating", False),
        "real_user": real_user,
        "is_console_admin": is_console_admin(real_user),
    }
