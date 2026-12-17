r"""从 campus-market 运行核心功能审查用例：

    .\.venv\Scripts\python.exe -X utf8 -B output/quality_review/run_reserve_review.py historical
    .\.venv\Scripts\python.exe -X utf8 -B output/quality_review/run_reserve_review.py current

历史模式只替换被测 reserve 函数，保持当前模型及依赖服务；不改写任何业务源文件。
"""

import importlib.util
import os
import sys
from pathlib import Path
from unittest.mock import patch

import django

project = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(project))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
django.setup()

from django.test.runner import DiscoverRunner  # noqa: E402

from output.quality_review import test_reserve  # noqa: E402

if sys.argv[1:] not in (["historical"], ["current"]):
    raise SystemExit("用法：run_reserve_review.py historical|current")

selected_reserve = test_reserve.reserve
if sys.argv[1] == "historical":
    source = project / "记录/03_分包开发与合并/交付原件/任务B/apps/transfers/services.py"
    # 使历史文件的 .models 导入解析到当前配套模型；不加载或改写历史数据库。
    spec = importlib.util.spec_from_file_location("apps.transfers.review_historical", source)
    historical = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(historical)
    selected_reserve = historical.reserve

with patch.object(test_reserve, "reserve", selected_reserve):
    failures = DiscoverRunner(verbosity=1).run_tests(["output.quality_review.test_reserve"])
sys.exit(bool(failures))
