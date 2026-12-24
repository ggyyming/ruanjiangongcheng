"""Exercise D offline from document-review with python -m ai_review.check_d."""

import os

import django
from django.core.management import call_command

from config import settings


def main():
    settings.DATABASES["default"]["NAME"] = ":memory:"
    os.environ["DJANGO_SETTINGS_MODULE"] = "config.settings"
    django.setup()
    call_command("check")
    call_command("makemigrations", "--check", "--dry-run")
    call_command("test", "ai_review")


if __name__ == "__main__":
    main()
