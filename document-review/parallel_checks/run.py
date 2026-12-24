"""Run Django checks for one work package without installing its two peers."""

import os
import sys
from pathlib import Path

from django.core.management import execute_from_command_line

ROOT = Path(__file__).resolve().parent.parent
APPS = {"A": "submissions", "B": "reviews", "C": "test_console"}


def main():
    commands = {"check", "makemigrations", "test"}
    if len(sys.argv) < 3 or sys.argv[1] not in APPS or sys.argv[2] not in commands:
        raise SystemExit("Usage: python parallel_checks/run.py A|B|C check|makemigrations|test ...")
    own = APPS[sys.argv[1]]
    if not (ROOT / own / "__init__.py").is_file():
        raise SystemExit(f"Missing real module: {own}/__init__.py")
    # Use the selected real app. Test doubles live beside this script, off manage.py's path.
    if any((ROOT / app).exists() for app in APPS.values() if app != own):
        raise SystemExit("Use a single-task checkout or run the integrated manage.py checks.")
    sys.path.insert(0, str(ROOT))
    from config import settings

    settings.INSTALLED_APPS = [*settings.INSTALLED_APPS, "submissions", "reviews", "test_console"]
    settings.DATABASES["default"]["NAME"] = ":memory:"
    settings.ROOT_URLCONF = "isolated_urls"
    if own == "test_console":
        settings.MIDDLEWARE.append("test_console.middleware.ImpersonationMiddleware")
    os.environ["DJANGO_SETTINGS_MODULE"] = "config.settings"
    execute_from_command_line([sys.argv[0], *sys.argv[2:]])


if __name__ == "__main__":
    main()
