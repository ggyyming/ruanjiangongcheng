# 任务 A（文件与版本）交接单

## 任务与基线

- 任务：实现任务 A 的本组提交、四种文件解析、原文定位、锁组、版本历史、原件下载和审查触发。
- 基线：开发包 A 所附 S1 工程（对应统一接口文档所列基线 `78383381e6fe2a28fe44543789d4d002dca1d733` 的隔离导出，不含 `.git`）。
- 实际环境：Windows、uv 0.11.2、uv 选用的 CPython 3.13.5、Django 5.2.17。
- 工作范围：仅修改/新增 `submissions/`、`pyproject.toml`、`uv.lock` 和本交接单；未修改 `config/`、`classroom/`、`parallel_checks/`、`docs/` 或其他模块。开发包无 Git，未创建分支或提交，按约定交回 ZIP。

## 变更文件

- 公开接口与实现：
  - `submissions/models.py`：`DocumentVersion`（原件、版本号、片段、原始文件名、格式、编码、无文本页、提交人、时间）及唯一/版本号约束。
  - `submissions/storage.py`：无公共 URL 的私有本机存储。
  - `submissions/parsing.py`：四格式校验、解析和位置映射。
  - `submissions/services.py`：先解析后写入、事务内复查权限和分组、版本递增、文件失败清理、提交后触发审查。
  - `submissions/views.py`、`submissions/urls.py`：上传、历史、阅读、下载四个入口及权限/审计。
  - `submissions/testing.py`：`create_test_version(work, number, segments)` 测试工厂。
  - `submissions/templates/submissions/{upload,history,detail}.html`：页面，继承公共 `base.html`，片段锚点为 `#seg-N`。
- 迁移：`submissions/migrations/0001_initial.py`（首个也是唯一新增迁移）。
- 测试：`submissions/tests/`（解析、服务、视图权限/审计/下载、样例解析）与 `submissions/tests/helpers.py`。
- 样例与说明：`submissions/samples/`（五个小型虚构样例及说明）、`submissions/README.md`（存储、解析约定、权限审计、自测命令）。
- 依赖：`pyproject.toml`、`uv.lock`。

## 依赖与迁移

- 直接运行依赖只新增解析所需的 `python-docx>=1.1,<2`（锁为 1.2.0）和 `pypdf>=5,<7`（锁为 6.21.4）；锁文件同时记录其传递依赖 `lxml 6.2.1`、`typing-extensions 4.16.0`。
- 迁移 `submissions.0001_initial` 只创建 `DocumentVersion`，依赖 `classroom.0001_initial` 和用户模型。隔离迁移应用成功，随后 `makemigrations --check --dry-run` 无变化。
- 原件默认保存到 `document-review/var/submissions/documents/`，随机 UUID 文件名，数据库只存相对名；不设公共 URL，`.url()` 明确拒绝。运行数据、虚拟环境、缓存和上传文件均不在交付包内。

## 接口与契约

- 未改动统一接口：`DocumentVersion` 提供 `id`、`work`（外键 `classroom.Work`）、`number`（同作品从 1 递增且唯一）、`segments`（JSONField，元素严格为 `index/location/text`）。
- 路由名、地址、方法和文件字段名均与 05 一致；`submissions.urls` 的 `app_name = "submissions"`。
- 额外实现字段（不替代公共字段）：`original`、`original_name`、`file_format`、`encoding`、`no_text_pages`、`submitted_by`、`submitted_at`；`DocumentVersion` 对 `Work` 使用 `related_name="versions"`。
- 位置规则：文本为物理行号（空行占号不产出片段）；DOCX 非空正文段落序号、顶层表格行列；PDF 每页非空提取文本行序号。DOCX 空段落不编号，合并单元格只输出一次。
- 调用 B 的方式：事务提交后经 `transaction.on_commit` 调用一次 `reviews.services.start_review(version_id)`，页面按版本调用 `reviews.services.review_status(version_id)`；A 不维护审查状态、不自动重试。触发函数捕获意外异常并写日志，已提交版本和原件保留；B 应自行记录 `failed`。
- 调用 C 的方式：所有入口调用 `test_console.api.can_submit` / `can_read`，并按动作记录 `audit`。上传成功记 `version/success`；无效或保存失败记目标 `group/invalid|failed`；越权记 `denied`；历史、阅读、下载按实际结果记 `success/denied/failed`。未登录由登录跳转处理，非学生/教师角色 403，范围外对象 404。
- 未修改 `config/`。整合时组长需把 `submissions` 加入 `INSTALLED_APPS`、在 `/submissions/` 挂载 `submissions.urls`；C 在班级/学生页放置首次提交、修订和历史入口。本包不提供真实 C/B 实现。

## 自测与结果

在 `document-review/` 执行（本机虚拟环境由 `uv sync --locked` 建立）：

| 命令 | 结果 |
| --- | --- |
| `uv sync --locked` | 通过，锁定环境可用 |
| `uv run --locked python parallel_checks/run.py A check` | 通过，0 issues |
| `uv run --locked python parallel_checks/run.py A makemigrations submissions` | 首次生成 `0001_initial`；复跑输出 `No changes detected in app 'submissions'` |
| `uv run --locked python parallel_checks/run.py A makemigrations --check --dry-run` | 通过，`No changes detected` |
| `uv run --locked python parallel_checks/run.py A test submissions classroom parallel_checks.contracts` | 通过，55 tests OK |
| `uv run --locked ruff check classroom submissions parallel_checks` | 通过 |
| `uv run --locked ruff format --check classroom submissions parallel_checks` | 通过，45 files already formatted |

测试覆盖要点：

- 四格式有效件与定位；UTF-8/UTF-8 BOM/GB18030；CRLF/CR/LF；空白、NUL、非法字节、伪装、损坏、加密、旧 `.doc`、纯扫描 PDF、混合 PDF。
- 四种格式各用内存生成的恰好 20 MiB 文件验证接收，并用多 1 字节验证拒绝；未提交大附件。PDF/DOCX 大文件由测试在内存中补齐大小。
- 首次有效提交同时建 `Work` 和 v1 并只触发一次审查；重复内容仍建新版本；S1 已有 `Work` 上创建 v1 不重复建作品；解析期间迁组在事务内被拒；无效首传不建作品且不锁组；无效修订不影响旧版。
- 首次有效提交后 classroom 分组入口同时拒绝迁出和迁入；文件写入失败、版本保存失败均回滚且无孤立文件；模拟审查触发失败仍保留版本/文件并可回读。
- 三个版本下载字节与原件一致；本组学生和负责教师可读；其他组、未分组学生、跨班教师、未知角色、未登录和教师上传均按约定拒绝并检查审计结果；缺失原件下载返回 404 且审计 `failed`。
- `create_test_version` 补齐必填字段、不触发审查、版本号唯一约束生效；样例文件可解析。

## 替身覆盖与未验证项

- 独立测试只通过 `unittest.mock.patch` 使用以下替身：`test_console.api.can_submit`、`can_read`、`audit`、`reviews.services.start_review`、`review_status`。其中权限测试用测试内的组/班级关系函数模拟授权结果，不代表真实 C 的实现或审计持久化。
- 未验证（需整合后执行）：
  - 真实 `test_console` 授权、代操作身份和审计持久化；真实 `reviews` 的 `start_review`、状态流转、失败落库、重试和候选定位。
  - 三包合并后的 `manage.py` 全量测试、真实路由与 `base.html` 页面人工走查、真实浏览器提交/下载。
  - “真实 B 在首传与修订各触发一次、候选定位到对应版本”的联调验收。
  - 并发提交/分组的数据库级竞争（本机 SQLite 事务串行；实现使用行锁与事务内复查，但未做多进程并发压测）。
  - 复杂真实 Word/PDF 的版式、扫描图像、内容控件、嵌套表格、页眉页脚等未支持提取内容；不做 OCR，仅提取文字。
- 已知取舍：DOCX 解压总量上限 128 MiB 以防压缩炸弹；DOCX 不提取页眉页脚、批注、图片、文本框、脚注和嵌套表；PDF 只对可提取文字编号，无文本页单列并提示图片未审查。

## 复现与交付

1. 解压交付包后进入 `document-review/`，用 Python 3.13 执行 `uv sync --locked`。
2. 按上表依次运行隔离检查、迁移、55 项测试和 Ruff。
3. 联调时由组长注册应用/路由并接入真实 B、C；C 提供上传、历史、详情、下载入口。
4. 无 Git 交付包为 `document-review/dist/DR-A.zip`，顶层仅有 `document-review/`，内部只含 `submissions/`、`pyproject.toml`、`uv.lock`、`工程设计/交接/A.md`。临时数据库、上传原件、缓存和虚拟环境不在包内。

样例文件位于 `submissions/samples/`，手工验收可从 `sample.md`、`sample-gb18030.txt`、`sample.docx`、`sample.pdf` 开始，再用 `sample-mixed.pdf` 检查无文本页提示。
