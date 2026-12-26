# 智能文档审查

本机课程演示版已接通教学班、分组、四种文件提交、版本历史、本地规则审查和教师复核。所有文档检查都在本机运行。工程测试控制台默认关闭。

| 要查什么 | 入口 |
| --- | --- |
| 整合后的入口、权限与复验步骤 | [07 整合与验收](工程设计/07_整合与验收.md) · [文件与版本](submissions/README.md) |
| 当前首版范围、验收与三人分工 | [04 首版需求与协作约定](工程设计/04_首版需求与协作约定.md) |
| 三人各自交给 Codex 开发 | [05 统一接口与并行交付](工程设计/05_统一接口与并行交付.md) · [06 分配与开工提示词](工程设计/06_分配与开工提示词.md) |
| 启动时的范围、问题和阶段划分 | [01 启动评审](工程设计/01_启动评审.md) |
| 架构、环境、数据与接口边界 | [02 架构与环境约束讨论稿](工程设计/02_架构与环境约束讨论稿.md) |
| S1 数据约束和验收 | [03 S1 实现与验收](工程设计/03_S1实现与验收.md) |
| 既有需求、模型、状态、验证证据 | [报告材料](docs/README_报告材料.md) · [需求规格说明书](docs/需求规格说明书.md) · [需求追踪矩阵](docs/附件/需求追踪矩阵.md) |
| 现有演示 | [可点击原型](docs/附件/原型/index.html) · [离线报告](docs/附件/实验报告离线阅读.html) |
| 历史资料 | [早期实施方案](历史实施方案.md) · [早期原型与模型原件](历史原件/) |

## 怎样审查文档

1. 学生从小组页上传一份文档，无需选择类型或模板。默认执行通用检查，不根据文件名或正文套用需求规格模板。
2. 教师打开作品的「阅读与审查」。阅读区保留原文位置，按标题、列表、长段和表格整理显示。没有明确标题时按片段提供导航。可用「专注阅读」收起右栏，随时查看原文或下载原件。模板无法匹配、检查未完成或失败时仍可阅读已提取的文字。
3. 通用检查使用本地易错词表，提示常见错别字、重复用字，以及部分相反的权限要求、数量限制和处理结果。只标记疑点，不改写原文。无法保证找到所有错字或判断任意逻辑谬误。图片和扫描页不做 OCR。
4. 教师可在「审查模板」为本班发布模板，每行填写一个必需章节标题，最多 20 个，每个最多 60 字。也可从样本文档预提取标题，再人工核对发布。模板只检查章节是否齐全及标题下有无正文，忽略常见的标题编号和 Markdown 标记。不会检查排版、关键词或章节顺序。
5. 本班负责教师可将本班模板或管理员发布的公共模板设为班级默认值。默认值仅影响新提交，停用后恢复通用检查。首次复核前可在「切换本篇模板」中为当前版本单独指定模板或恢复通用检查。旧候选留在执行记录中。已有复核决定时请提交新版。
6. 旧版数据库升级只需执行 `manage.py migrate`，包括历史辅助审查在内的原有记录保留。外部模型调用和入口已移除。已完成的旧审查不会自动重跑。

## 本机启动## 本机启动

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
