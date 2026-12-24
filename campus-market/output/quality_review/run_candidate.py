r"""从 campus-market 运行：.\.venv\Scripts\python.exe -B output/quality_review/run_candidate.py。

只在测试进程中替换被测函数；不改写 apps 下的代码。
"""

import os
import sys
from pathlib import Path
from unittest.mock import patch

import django

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
django.setup()

from django.test.runner import DiscoverRunner  # noqa: E402

from output.quality_review import test_edit_item  # noqa: E402
from output.quality_review.candidate_edit_item import edit_item  # noqa: E402

with patch.object(test_edit_item, "edit_item", edit_item):
    failures = DiscoverRunner(verbosity=1).run_tests(["output.quality_review.test_edit_item"])
sys.exit(bool(failures))
