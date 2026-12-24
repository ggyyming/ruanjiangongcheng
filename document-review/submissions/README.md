# submissions · 文件与版本

本应用实现任务 A：按组提交四种文件、保存私有原件、提取可定位片段、递增版本、回看/下载以及提交后触发审查。路由和公共字段遵循 `工程设计/05_统一接口与并行交付.md`。

## 页面与入口

| 路由名 | 地址 | 说明 |
| --- | --- | --- |
| `submissions:upload` | `/submissions/groups/<group_id>/upload/` | 仅本组学生。GET 显示表单，POST 字段 `file`，每次必须且只能一个文件 |
| `submissions:history` | `/submissions/works/<work_id>/` | 本组学生和负责教师可读，按版本倒序显示 |
| `submissions:detail` | `/submissions/versions/<version_id>/` | 显示版本元数据、审查状态和原文片段，片段锚点为 `#seg-1` 起 |
| `submissions:download` | `/submissions/versions/<version_id>/download/` | 权限检查后以附件返回原件，不提供公共文件地址 |

应用挂在 `/submissions/` 前缀，学生班级页提供首次提交与修订入口，作品页提供历史入口。模板继承 `templates/base.html`，位于 `submissions/templates/submissions/`。

## 存储

原件通过 `submissions.storage.PrivateDocumentStorage` 写入本机，默认目录是 `document-review/var/submissions/`，文件名使用随机 UUID 加格式扩展名，不使用上传者文件名作路径。数据库保存相对存储名，`original_name` 单列保留展示和下载文件名。该存储没有公共 URL，调用 `.url()` 会抛出 `NotImplementedError`，只有 `download` 路由在调用 `test_console.api.can_read` 后读取字节。

需要改本机存储位置时可配置 Django 设置 `SUBMISSIONS_STORAGE_ROOT`；未配置时使用上述默认目录。测试通过该设置指向临时目录。运行数据库、`var/` 和上传原件都不应提交或打进交付压缩包。

## 解析与定位约定

单份文件按实际字节数判断，上限为 20,971,520 字节（20 MiB，含）。扩展名只接受 `.md`、`.txt`、`.docx`、`.pdf`（大小写不敏感），并与内容签名交叉核对。每个片段严格为 `{"index": 整数, "location": 字符串, "text": 字符串}`，`index` 在本版从 1 连续递增。

- **`.md` / `.txt`**：先严格尝试 UTF-8（可带 BOM；带 BOM 时实际编码记为 `utf-8-sig`），否则严格尝试 GB18030。拒绝 NUL、纯空白、两种编码都不能解码的内容。`\r\n` 和 `\r` 都算一次换行；位置是物理行号（从 1 开始），空行保留行号但不生成片段。
- **`.docx`**：ZIP 必须完整、未加密、具有 DOCX 必要部件，且解压声明总量不超过 128 MiB（防压缩炸弹）。按正文顺序遍历段落和顶层表格；正文中空段落不编号，非空正文段落记为“第 N 段”。顶层表格从第 1 表起全部编号，行、列从 1 开始，合并单元格只在首次网格位置输出一次，单元格内多段用换行连接。不提取页眉页脚、批注、图片、文本框、脚注和嵌套表格，也不推断 Word 分页。
- **`.pdf`**：要求可见 PDF 头，严格读取，拒绝加密、损坏和零页文件。只做文字提取，不做 OCR；每页对非空提取文本行从 1 编号，位置为“第 P 页第 L 行”。至少一页有文字才接收；无文字页记入 `no_text_pages`，纯扫描/空白件拒收。混合 PDF 接收，页面列出无文字页并提示图片内容未审查。

解析全部在内存完成，成功后才进入数据库事务。原始字节、片段及位置、编码、无文本页和提交信息都绑定到同一 `DocumentVersion`。

## 提交、锁组与失败

`submissions.services.submit_version(user, group, raw_name, data, *, request=None)` 先解析，再在 `transaction.atomic(durable=True)` 中锁定小组、重新查询当前 `Enrollment` 并再次调用 `test_console.api.can_submit`。解析期间被迁出的学生会被拒绝，不产生数据。

事务内无作品时创建 `classroom.Work` 和 v1，已有作品时只取当前最大版本号加一并新建版本；相同内容也保留。`(work, number)` 有唯一约束，版本号至少为 1。作品标题取首次上传文件名去掉扩展名（最多 160 字符），修订不改标题。首次有效提交因此沿用 classroom 既有“存在 Work 即锁组”的判断，迁出和迁入都会在分组入口被拒绝。

网页提交在同一事务记录上传成功审计，审计写库失败返回 503。原件先写入私有存储，再保存版本，均在事务内。保存或提交失败时回滚作品/版本并删除本次新写文件，不影响旧版本文件。`transaction.on_commit` 中调用一次 `reviews.services.start_review(version_id)`；A 捕获启动异常并调用 B 的 `record_start_failure` 登记失败，已提交版本和原件保留。B 按统一约定落库 `failed` 等状态并负责手动重试，A 不维护审查状态表。读取 `reviews.services.review_status` 失败时页面显示“审查状态暂不可用”，仍可阅读原文，不显示零问题。

## 权限与审计

- 未登录请求按 `login_required` 跳转登录；非学生/教师角色拒绝为 403；教师调用上传拒绝为 403；非本组成员、其他班学生、非负责教师等范围外对象返回 404。
- 上传只允许当前本组学生；版本历史、原文和下载只允许本组学生或负责教师，全部由 `test_console.api.can_submit` / `can_read` 判定。服务端总是从 URL 主键回查作品、小组和班级。
- 每个读写入口都调用 `test_console.api.audit(request, *, action, object_type, object_id, outcome)`。上传按成功版本记 `version/success`，无效文件或权限不足记目标组 `group/invalid` 或 `group/denied`，保存失败记 `group/failed`；历史记 `work/history`，详情记 `version/read`，下载记 `version/download`，成功、拒绝和文件缺失分别记录对应结果。审查失败由 B 记录。

## 测试工厂与样例

`submissions.testing.create_test_version(work, number, segments)` 只创建必需的已保存版本记录，补齐提交人、格式和编码等必填项，不写原件、不触发审查；供 B/C 测试使用。

`submissions/samples/` 提供小型虚构样例：UTF-8 Markdown、GB18030 文本、含段落和表格的 DOCX、普通 PDF 和含无文本页的混合 PDF。`tests/test_samples.py` 会解析这些样例核对元数据。大文件边界由测试在内存中生成，不提交 20 MiB 附件。

## 本模块自测

在 `document-review/` 的独立 Python 3.13 环境运行：

```powershell
uv sync --locked
uv run --locked python manage.py check
uv run --locked python manage.py makemigrations --check --dry-run
uv run --locked python manage.py test submissions classroom.test_integration parallel_checks.contracts
uv run --locked ruff check classroom submissions parallel_checks
uv run --locked ruff format --check classroom submissions parallel_checks
```

隔离测试用 `unittest.mock.patch` 模拟 `test_console.api.*` 和 `reviews.services.*`，授权和审查结果只代表替身契约，不代替三包合并后的真实联调。依赖只新增解析所需的 `python-docx` 和 `pypdf`（及锁文件中的传递依赖）。
