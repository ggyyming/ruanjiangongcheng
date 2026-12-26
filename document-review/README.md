# 智能文档审查

本机课程演示版已接通教学班、分组、四种文件提交、版本历史、本地规则审查和教师复核。工程测试控制台与 DeepSeek 辅助审查默认关闭。

| 要查什么 | 入口 |
| --- | --- |
| 整合后的入口、权限与复验步骤 | [07 整合与验收](工程设计/07_整合与验收.md) · [文件与版本](submissions/README.md) · [DeepSeek](ai_review/README.md) |
| 当前首版范围、验收与三人分工 | [04 首版需求与协作约定](工程设计/04_首版需求与协作约定.md) |
| 三人各自交给 Codex 开发 | [05 统一接口与并行交付](工程设计/05_统一接口与并行交付.md) · [06 分配与开工提示词](工程设计/06_分配与开工提示词.md) |
| 启动时的范围、问题和阶段划分 | [01 启动评审](工程设计/01_启动评审.md) |
| 架构、环境、数据与接口边界 | [02 架构与环境约束讨论稿](工程设计/02_架构与环境约束讨论稿.md) |
| S1 数据约束和验收 | [03 S1 实现与验收](工程设计/03_S1实现与验收.md) |
| 既有需求、模型、状态、验证证据 | [报告材料](docs/README_报告材料.md) · [需求规格说明书](docs/需求规格说明书.md) · [需求追踪矩阵](docs/附件/需求追踪矩阵.md) |
| 现有演示 | [可点击原型](docs/附件/原型/index.html) · [离线报告](docs/附件/实验报告离线阅读.html) |
| 历史资料 | [早期实施方案](历史实施方案.md) · [早期原型与模型原件](历史原件/) |

## 怎样审查文档

1. 学生上传时可自动识别或指定需求规格说明书、AI 智能体使用验证报告、需求分析质量验证报告、设计说明书、测试报告、项目总结或通用文档。标题和章节不足以确定类型时走通用检查。提交只触发本地规则。
2. 在「审查标准」中，管理员可维护公共标准，负责教师可维护本班标准。支持手填或从文档预提取最多 20 个标题，核对后发布。每个标题最多 60 字。自定义检查限章节存在性、空章节、占位符和部分结果冲突。修改时发布新标准并停用旧版。学生只能选择本班可用的标准。
3. 「审查结果」可按优先级、类别和复核状态筛选，点击位置与原文互相定位。可导出本地 TXT 报告，查看与上一版的提取文本差异。任一版本超过 3,000 个片段时改为打开原文手工对照。未命中规则不代表内容正确。
4. 已有旧结果时，负责教师本人可在首次复核前选择「切换审查标准」并按新标准重新审查。执行记录可查看原候选，旧项不再计入待复核数。已有复核决定时请提交修订版，已确认的问题仍需教师核实后单独确认解决。
5. [DeepSeek 辅助审查](ai_review/README.md)只允许负责教师本人逐次确认发送和费用。确认页显示提取正文与序号的 JSON 实际大小，上限 120,000 字节。自定义标准文本不外发。AI 结果仅供教师本人核对，单独保存。

本地规则优先核对结构和明确的文本证据。例如需求规格检查验收关联和术语，AI 使用报告检查空字段、工具记录和证据限制。冲突提示仅覆盖同一序号对应相反结果的明确句式，不能验证事实或外部附件。没有评分或排名。

## 本机启动

进入 `document-review`，使用 Python 3.13 和 uv。

```powershell
uv sync --locked
uv run --locked python manage.py migrate
uv run --locked python manage.py seed_demo
uv run --locked python manage.py runserver 127.0.0.1:8001
```

打开 [本机页面](http://127.0.0.1:8001/)。以下简单口令仅供本机课程演示，不要将服务开放到局域网或公网。旧版默认演示库在首次切换时执行 `uv run --locked python manage.py seed_demo --upgrade`，保留原账号 ID 与教学数据，旧会话需重新登录。名称冲突或旧账号密码已修改时整批取消。

| 账号 | 演示密码 |
| --- | --- |
| `root`（应用管理员） | `123456` |
| 教师一 | `jiaoshiyi` |
| 教师二 | `jiaoshier` |
| 学生一 | `xueshengyi` |
| 学生二 | `xueshenger` |

要使用管理员功能，请在首次初始化后用下列命令启动服务。若服务器已运行，请先按 `Ctrl+C` 停止。仅限本机演示，演示口令不能用于真实部署。

```powershell
$env:TEST_CONSOLE_ADMIN_IDS = uv run --locked python manage.py shell -v 0 -c "from classroom.models import User; print(User.objects.get(username='root', role='admin').pk)"
$env:TEST_CONSOLE_ENABLED = "1"
uv run --locked python manage.py runserver 127.0.0.1:8001
```

使用 `root` 登录后自动进入[工程测试控制台](http://127.0.0.1:8001/test-console/)，可创建、停用、恢复师生账号，直接入班分组或代操作。两名教师均无管理权限，即使旧配置仍保留教师 ID。管理员本人没有授课、提交和复核权限。停用会注销该账号，恢复后需重新登录，教学数据保留。

先以教师身份建班、创建小组并复制邀请码。切换到学生账号入班，再以教师身份打开班级页面，从学生名单分组。可以用两个浏览器配置文件同时保留教师和学生会话。

学生从小组页上传自己的文档。测试资料单独分发，不随应用安装。

教师从班级总览查看结果、逐条复核。学生提交修订版后，教师从版本历史打开旧版，核对新版再确认解决。原件保存在本机私有目录 `var/submissions/`。请勿把原件、数据库或密钥加入交付包。

```powershell
uv run --locked python manage.py check
uv run --locked python manage.py makemigrations --check --dry-run
uv run --locked python manage.py test
uv run --locked python manage.py test parallel_checks.contracts
uv run --locked ruff check config classroom submissions reviews test_console ai_review parallel_checks manage.py
```

## 历史原型

从本目录运行原型检查（需 Node.js）：

```powershell
Set-Location 'docs/附件/原型'
node check-state.cjs
node check-classroom.cjs
```

原型中仍保留旧联合演示模块以对应历史记录，演示本项目时选择智能审查系统。原型测试只检查预置数据和前端逻辑。工程共用规则见[仓库根目录](../README.md)。
