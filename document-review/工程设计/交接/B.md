# 交接单 · B · 审查与复核

- 负责人：熊超凡；日期：2026-12-24；分支建议：`codex/dr-b-reviews`（本次为无 Git 开发包，按 ZIP 方式交回）
- 基线：开发包内 S1 代码 + 工程设计 04/05/06 与任务书《任务B_审查与复核.md》

## 1. 变更文件

全部位于 `reviews/`（新应用），另新增本交接单：

```text
reviews/__init__.py
reviews/apps.py
reviews/models.py            ReviewTask / ReviewRun / Issue / Decision / Resolution
reviews/migrations/0001_initial.py
reviews/rules.py             四类本地规则 + 人工核对规则
reviews/services.py          start_review / review_status / review_summary / retry_review / decide_issue / resolve_issue
reviews/views.py             detail / retry / decide / resolve 页面
reviews/urls.py              app_name="reviews"
reviews/templates/reviews/detail.html
reviews/tests/               factories.py / test_rules.py / test_services.py / test_views.py
工程设计/交接/B.md
```

未修改 config/、classroom/、parallel_checks/ 或其他公共文件；未新增依赖。

## 2. 迁移

- `reviews.0001_initial`，依赖 `submissions.0001_initial` 与 `AUTH_USER_MODEL`。
- 版本外键用字符串引用 `"submissions.DocumentVersion"`，不复制 A 的表。
- 生成方式：`uv run --locked python parallel_checks/run.py B makemigrations reviews`（独立环境，内存库）。

## 3. 接口（与 05 一致）

```python
reviews.services.start_review(version_id) -> None
reviews.services.review_status(version_id) -> "pending"|"running"|"completed"|"failed"
reviews.services.review_summary(work_id) -> dict
# 示例：{"version_id": 9, "status": "completed", "pending_count": 2,
#        "unverified_count": 1, "has_history_open": True}
```

- `start_review` 幂等：执行中/已完成不重跑；失败落库（任务 failed + 执行记录），不发布部分候选，不回滚版本。
- 重试仅失败状态且本组学生或负责教师（`test_console.api.can_read`）可发起；历次失败记录保留。
- `decide_issue(user, issue_id, decision, reason)`：仅负责教师（`api.can_review`）；decision 取 confirm/reject/unverified；理由必填；历史只追加、最新为准；已解决不可改判。
- `resolve_issue(user, issue_id, revision_id, reason)`：仅已确认问题；对照同一作品更高版本；拒绝跨作品、相同/更早版本、无依据与重复解决。
- 权限与审计调用 `test_console.api`（can_read/can_review/audit，action=retry/decide/resolve，outcome=success/denied/invalid/failed）；独立测试中用 `unittest.mock.patch` 打桩。

路由与 05 表一致：`reviews:detail`（GET）、`reviews:retry`（POST）、`reviews:decide`（POST）、`reviews:resolve`（POST）。

## 4. 规则引擎说明（本地确定性，未接入外部 AI）

- 输入：版本的有序片段（`{"index","location","text"}`），支持跨行/跨段/跨页引用。
- 章节缺项：识别 TPL-01~08 标题（含"# 6. 质量要求"、"6. 质量要求"等编号形态）或显式映射（"TPL-06 见第 4 节"），映射目标按"第 N 节/N."定位；缺项只引模板编号、不编造行号；空标题提示内容待补充；"不适用"缺理由单独提示，有理由转人工核对。
- 模糊表述：命中"尽快、适当、及时、友好"，附原文位置。
- 验收条件缺失：编号需求（R-01、DR-R-01）无同条验收且无按编号关联的验收依据；不同编号不互相抵消。
- 术语不一致：同版共现"学生/读者"或"教师/老师"，附全部出现位置。
- 人工核对：未编号需求语句（以"需要/系统应/必须/应当/应/不得"开头且不含编号）与不适用有理由的声明。
- 已知启发式限制：标题识别按"# 或数字编号开头、≤40 字符"判定；跨页位置由 A 的片段位置字段承载，本模块原样引用。

## 5. 实测命令与结果（Windows 11，Python 3.13，Django 5.2.17，SQLite 内存库）

```text
uv sync --locked                                        → 成功（无新依赖）
uv run --locked python parallel_checks/run.py B check   → System check identified no issues
uv run --locked python parallel_checks/run.py B makemigrations --check --dry-run → No changes detected
uv run --locked python parallel_checks/run.py B test reviews classroom parallel_checks.contracts → Ran 59 tests，OK
uv run --locked ruff check classroom reviews parallel_checks          → All checks passed
uv run --locked ruff format --check classroom reviews parallel_checks → 39 files already formatted
```

## 6. 测试覆盖与替身范围

- 规则正反例：任务书固定文本表全部场景（含"TPL-06 见第 4 节"可定位、R-02 依据不抵消 R-01、单称呼不触发术语等），另覆盖缺项不编行号、多位置证据。
- 服务：执行状态机、失败不发布候选、重试保留失败历史且版本数不变、重复 start 幂等、摘要 None/零计数/历史未结语义、决定历史与改判边界、解决的跨作品/同版/无依据/重复拒绝。
- 视图：读取/复核权限拒绝 403、空理由拒绝、决定与解决成功路径、失败重试页面闭环、audit 调用。
- 隔离：两组同名候选处理一组不影响另一组；学生与跨班教师写入被拒；两组摘要计数互不混用。
- 替身：`submissions.testing.create_test_version` 建版本；`test_console.api.*` 以 mock 打桩；测试未导入 parallel_checks，运行代码未绕过授权或硬编码对方结果。
- 未测项：真实并发竞态（SQLite 单进程下以 select_for_update + 状态守卫近似，集成后可复核）；浏览器人工走查未做；与 A、C 真实模块的联调待集成者执行。

## 7. 复现步骤

```powershell
cd document-review
uv sync --locked
uv run --locked python parallel_checks/run.py B check
uv run --locked python parallel_checks/run.py B makemigrations reviews
uv run --locked python parallel_checks/run.py B makemigrations --check --dry-run
uv run --locked python parallel_checks/run.py B test reviews classroom parallel_checks.contracts
uv run --locked ruff check classroom reviews parallel_checks
uv run --locked ruff format --check classroom reviews parallel_checks
```

## 8. AI 使用说明

本模块由 Codex 按开工提示词生成骨架与实现，人工（熊超凡）核对业务口径并确认关键决定：候选只提示不判定质量、决定历史只追加、解决仅限同作品更高版、缺项不编造行号、提示信息用 session 而非公共配置未启用的 messages 框架。测试失败驱动的两处修复：视图/服务层权限打桩目标统一为共享模块 `test_console.api`，以及测试客户端需 force_login 后教师决定才能落库。
