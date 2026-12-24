from django.apps import AppConfig


class TestConsoleConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "test_console"
    verbose_name = "工程测试控制台"
