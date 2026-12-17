# 任务 C · 管理员查阅与敏感词审查

**负责人**　陈荣诚　｜　**分配任务**　C　｜　[抽签记录 DM-20261217-01](../站内私信需求与任务拆分.md)

**目标**　所有私信在写入前经过同一套检查。获授权管理员能查询完整会话，每次打开详情均可追溯。开发分支 `codex/dm-c`。无需等待 A 的发送服务或 B 的未读接口。

## 开发范围与交付顺序

### C0　先交付敏感词检查

- 独占 `apps/messaging/moderation.py`、`apps/messaging/sensitive_words.txt`、`apps/messaging/tests/test_moderation.py`。检查函数只依赖 Python 标准库及 Django 的 `ValidationError`，不导入业务模型或视图。复用 A0 的包初始化文件。
- 词表采用 UTF-8，每行一个词，忽略空行及首尾空白。对正文和词条分别用 `casefold()` 后做子串包含匹配，不改原文。首版不做拆字、谐音或语义判断。测试用虚构词，交接时注明实际词表位置及生效方式。
- 检查函数仅负责判定，参数与异常见共同约定。禁止保存被拒正文、写入日志或直接发送消息。词表不可读取时不能静默放行。A 负责提示、保留表单输入和中止写入。
- 单测通过后单独交付 C0 提交号给 A。

### C1　基于 A0开发只读后台

- 仅你改 `config/data_admin.py`，使用现有 `data_site` 注册 `Conversation`。专用管理类可放 `apps/messaging/review_admin.py`，专用模板放 `apps/messaging/templates/admin/messaging/`。提供 `query_label` 以适配现有控制台，不改其他模型的权限。
- 使用控制台的 `market_data:messaging_conversation_changelist` 和 `market_data:messaging_conversation_change`（后者只读）。列表显示双方账号、物品和最近消息时间，不显示正文。可按任一方用户、物品、消息时间范围筛选，时间按项目时区。只要有消息落入范围就列出该会话一次。详情仍展示完整历史。
- 同时校验 `is_active`、`is_staff` 和 `has_perm("messaging.view_conversation")`。现有 `QueryAdmin` 默认允许控制台工作人员查看，不能直接沿用其查看规则。菜单、列表、详情和直接访问都要受限。禁止新增、编辑、删除、代发和批量写操作，包括超级管理员使用该入口时。
- 详情按消息 ID 升序展示发送方、接收方、时间和转义后的正文。每次授权成功打开详情新增一行 `ConversationAccess`，记录会话、管理员和时间。列表和被拒请求不记为成功查阅。禁止更新 `read_at`、调用 B 的已读接口或复制正文到审计记录。不要另开可绕过权限的消息管理入口。
- 用测试库直接建立两组会话和消息，包括一条未读消息。用普通用户、无权工作人员、授权工作人员三种身份验证，不依赖 A1 或 B 的页面。

## 独立验收

| 编号 | 操作 | 预期 |
| --- | --- | --- |
| C-01 | 测试词表含「测试禁词」、`DemoWord` 和空行，分别输入正常句、句中命中、英文混合大小写 | 正常句返回 `None`，其余命中抛约定异常，空行不误拦 |
| C-02 | 通过菜单及直接地址访问列表、详情 | 仅授权管理员能查看全站记录。无权账号得不到正文，也无成功查阅记录 |
| C-03 | 按咨询人、物主、物品、时间区间筛选，打开命中多条消息的会话 | 列表不重复，详情包含区间外历史，双方和顺序正确 |
| C-04 | 同一管理员打开详情两次，尝试 POST 编辑、删除 | 新增两条查阅记录，不允许修改或删除，消息正文和已读时间不变 |
| C-05 | 与 A 联调，分别拦截首次发送和回复，再发送合法内容 | 首发不产生空会话，回复不改变摘要或未读，合法消息仅写入一次 |

从 `campus-market/` 执行。后台测试归 `apps/messaging/tests/test_review_admin.py`。

```powershell
uv run python -m unittest discover -s apps/messaging/tests -p test_moderation.py
uv run python manage.py check
uv run python manage.py test apps.messaging.tests.test_review_admin
```

交付 C0、C1 提交号、词表维护说明、权限配置和测试结果。

## 三人共同约定 v1

每份任务书都包含本节，拿到仓库和本人的任务书即可开工。路径相对 `campus-market/`。A0 已完成（`7556955`），三人从包含 A0 和本次分配记录的同一提交分别建分支。字段、路径或返回值需要变更时，先由集成负责人同步三份约定，再改实现。

### 并行顺序和文件归属

| 成员 | 第一批独立工作 | 后续工作与文件边界 |
| --- | --- | --- |
| A1 · 汪涵超 | 在 A0 基础上实现发送服务和用户页面 | 负责列表、对话和物品入口。维护私信模型、迁移和主路由 |
| B · 熊超凡 | 用固定样例和模拟响应开发导航、轮询与已读交互 | 引入 A0 后直接在测试库创建消息，验证查询和更新。独占 `templates/base.html`、未读接口和提醒脚本 |
| C · 陈荣诚 | **C0** 单独提交不依赖模型的词表、检查函数和单测，发出提交号 | 引入 A0 后用测试库验证后台查询和留痕。独占 `config/data_admin.py`、审查模块及后台页面 |

A0 在 `apps/messaging/` 建包，注册 `apps.messaging`，创建 `tests/__init__.py` 和 `0001_initial`。根路由挂载 `/messages/` 到 `apps.messaging.urls`，命名空间 `messaging`。该模块以空前缀包含 `apps.messaging.read_urls`，后者不设独立命名空间。A0 提供仅含 `urlpatterns = []` 的 `read_urls.py`，此后仅 B 修改它。

B、C 可直接用 A0 做数据库测试，A 合入 C0 后可验证真实拦截。各自保留独立提交，集成时只引入每个公共提交一次。禁止各建一套模型、迁移或提交临时放行逻辑。不要改原有 `loans.Notification`、共享样式表、锁文件或提交本地数据库。

### 数据字典

应用标签 `messaging`。下表均由 A 建模，主键均为 `id: BigAutoField`。用户外键指向 `settings.AUTH_USER_MODEL`，物品外键指向 `catalog.Item`。外键用 `PROTECT`，默认 `related_name="+"`，例外见表。时间均为带时区的 `DateTimeField`，除 `read_at` 外均自动记录创建时间。未特别说明的字段均非空。

| 模型 | 字段与约束 | 写入归属 |
| --- | --- | --- |
| `Conversation` | `item` 物品外键，`owner` 物主、`initiator` 咨询人均为用户外键，`created_at`。唯一键 `(item, owner, initiator)`，双方不能相同 | A 首次成功发送时创建，回复不交换角色 |
| `Message` | `conversation` 会话外键，反向名 `messages`，`sender`、`recipient` 用户外键，`body: CharField(max_length=500)`，`created_at`，`read_at` 允许空、默认 NULL | A 新建，B 只更新 `read_at`。双方必须恰为会话两人 |
| `ConversationAccess` | `conversation` 会话外键，`reviewer` 管理员用户外键，`viewed_at` | C 每次授权打开详情新增一条，不复制正文 |

`PROTECT` 用于保留会话和查阅历史，会阻止直接删除有关联记录的账号或物品。实现前核对现有后台删除流程，不要通过级联删除来清空历史。

消息按 `id` 升序展示，最大 `id` 对应最新一条。摘要、最近时间和未读数均从消息派生，不另存计数或生成业务通知。后台查阅使用 Django 自动生成的 `messaging.view_conversation` 权限，须同时满足有效工作人员身份。

### 发送与审查接口

```python
# A · apps.messaging.services
def send_message(*, actor, body: str, item_id: int | None = None,
                 conversation_id: int | None = None) -> Message: ...

# C · apps.messaging.moderation
def validate_message_body(*, body: str) -> None: ...
```

- A 从 `request.user` 取 `actor`。首次联系传 `item_id`，回复传 `conversation_id`，必须且只能传其一。服务端推导接收方。只允许当前已认证的有效普通用户发送，既有会话可在物品下架后继续回复。
- A 核验权限和目标，正文先 `strip()`，长度 1～500，再调用 C。通过后在同一事务内取得或创建会话并写入消息。成功返回已保存的 `Message`，B 无须接收回调。
- C 通过时返回 `None`。命中时抛 Django `ValidationError("消息包含敏感词，请修改后发送", code="sensitive_word")`。A 对参数和长度错误分别用 `invalid_target`、`invalid_body`。校验失败返回原表单及错误，保留输入，不写会话或消息。权限不足抛 `PermissionDenied`，不存在或非参与者访问会话统一返回 404。
- 页面使用登录会话。发送、标已读都用 POST 表单和 CSRF 校验。GET 读取消息不改变已读状态。人员姓名、学工号、私密联系方式与交付地点均不从业务记录带入聊天页面。

### 联合验收用例

测试库中乙发布物品 7，甲、丙分别向乙咨询。会话 11 有甲发给乙的消息 101、102，会话 12 有丙发给乙的消息 103，均未读。编号仅作示例，自动测试使用实际主键。

1. 甲先发送命中测试词的首条消息，确认无空会话。改正后按上述样例发送三条，乙看到总数 3、分会话 2 和 1。
2. 授权管理员查看会话 11，新增一条查阅记录，乙仍有 3 条未读。无权限工作人员打不开详情。
3. 乙读到 102 后仅剩会话 12 的 1 条未读。乙回复敏感内容被拦截，甲没有红点。正常回复后甲收到一条私信。
4. 乙读完会话 12 后红点消失。原站内通知、申请、流转和资金状态均保持原样。
