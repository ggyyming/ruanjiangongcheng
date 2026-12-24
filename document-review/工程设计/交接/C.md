# 任务 C 交接单 · 班级与测试控制台

- 成员：汪涵超
- 任务：班级总览、统一权限检查、工程测试控制台与代操作审计（DR-R-09/12/13/14、DR-Q-01、Q-04、Q-08）
- 基线：`78383381e6fe2a28fe44543789d4d002dca1d733`
- 分支：`codex/dr-c-console`（或按 ZIP 方式交回 `document-review/dist/DR-C.zip`）

## 变更文件

新增：

- `test_console/__init__.py`、`apps.py`
- `test_console/models.py`（`AuditLog`）
- `test_console/api.py`（`can_submit` / `can_read` / `can_review` / `audit`）
- `test_console/middleware.py`（`ImpersonationMiddleware`）
- `test_console/context_processors.py`（`console`）
- `test_console/views.py`、`forms.py`、`urls.py`
- `test_console/migrations/0001_initial.py`
- `test_console/templates/test_console/index.html`
- `test_console/tests/`（`test_api.py`、`test_console.py`、`test_overview.py`）
- `classroom/services.py`（`assignment_error`，教师页面与控制台共用）
- `工程设计/交接/C.md`（本文件）

修改：

- `classroom/views.py`：`assign_group` 改用 `assignment_error`；`class_detail` 教师总览改用 `group_view`
- `templates/base.html`：加控制台入口与代操作提示
- `templates/classroom/teacher.html`：总览表新增最新版本、审查状态、待复核、待核实、历史未结

## 依赖与迁移

- 无新增第三方依赖，沿用现有 `uv.lock`。
- 迁移：`test_console/migrations/0001_initial.py`（`AuditLog`），`makemigrations --check` 无遗漏。

## 提供给 A、B 的接口

```python
# test_console.api
can_submit(user, group) -> bool            # 本组学生
can_read(user, work) -> bool               # 本组学生或负责教师
can_review(user, work) -> bool             # 仅负责教师
audit(request, *, action, object_type, object_id, outcome) -> None
```

- `request.real_user` 为真实操作者，代操作时 `request.user` 为业务身份、`request.is_impersonating` 为真。
- 路由：`test_console:index`（`/test-console/`）、`test_console:exit`（`/test-console/exit/`），另有 `create_student`、`enroll`、`assign`、`impersonate` 四个 POST 内部路由。

## 需要集成者接入的三处（C 未改 `config/`）

1. `INSTALLED_APPS` 加入 `test_console`。
2. `MIDDLEWARE` 在认证中间件之后加入 `test_console.middleware.ImpersonationMiddleware`。
3. `TEMPLATES` 的 `context_processors` 加入 `test_console.context_processors.console`（未注册时模板中对应变量为空，不影响渲染）。
4. 根 `urls.py` 挂载 `path("test-console/", include("test_console.urls"))`。

## 控制台启用方式

- 默认关闭。本机显式配置两个 settings 项：`TEST_CONSOLE_ENABLED=True`、`TEST_CONSOLE_ADMIN_IDS=[<指定用户主键>, ...]`。
- 缺任一配置、非本机或非指定管理员，直接访问控制台与写入接口均拒绝（403）。

## 实测命令与结果

```text
uv run --locked python parallel_checks/run.py C check                        -> no issues
uv run --locked python parallel_checks/run.py C makemigrations test_console  -> 0001_initial
uv run --locked python parallel_checks/run.py C makemigrations --check --dry-run -> No changes detected
uv run --locked python parallel_checks/run.py C test test_console classroom parallel_checks.contracts
    -> Ran 27 tests · OK
uv run --locked ruff check classroom test_console parallel_checks            -> All checks passed
uv run --locked ruff format --check classroom test_console parallel_checks   -> 40 files formatted
```

## 替身覆盖范围

- `submissions`、`reviews` 使用 `parallel_checks` 内的替身；总览测试用 `patch("reviews.services.review_summary")` 提供摘要样例。
- 权限函数（`can_submit` 等）与审计、中间件、控制台均使用真实实现，未 mock 自己负责的授权。

## 未测项

- 与 A、B 真实模块的联调（版本查询、审查摘要、代上传、代复核）留待集成后验证。
- 控制台的实际开关（settings 配置）与浏览器人工走查未在本机真实环境执行。

## 复现步骤

```powershell
cd document-review
uv sync --locked
uv run --locked python parallel_checks/run.py C test test_console classroom parallel_checks.contracts
uv run --locked ruff check classroom test_console parallel_checks
```
