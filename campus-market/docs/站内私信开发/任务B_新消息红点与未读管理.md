# 任务 B · 新消息红点与未读管理

**负责人**　熊超凡　｜　**分配任务**　B　｜　[抽签记录 DM-20261217-01](../站内私信需求与任务拆分.md)

**目标**　让收件人在任意普通用户页面发现未读私信，打开对应对话后仅清除已展示的未读。开发分支 `codex/dm-b`。无需等待 A 的聊天页面、发送服务或 C 的词表。

## 开发范围与交付顺序

1. **先验证页面交互**。用下方的 JSON 和 HTML 样例做本地测试页面，模拟接口响应。先验证红点显示、分会话数字、切换前后台和失败处理。测试替身不接到正式路由。自行维护 `apps/messaging/static/messaging/inbox.js` 与 `inbox.css`。
2. **基于 A0**，接管 `apps/messaging/read_urls.py`，实现 `apps/messaging/read_views.py` 及 `apps/messaging/tests/test_unread.py`。测试用 Django ORM 直接建会话和消息，无须调用 A 的发送服务。只读会话和消息，仅写 `Message.read_at`，不建新表。
3. **导航接入**。仅你改 `templates/base.html`。在现有站内通知旁给已登录普通用户增加「私信」链接、红点、可访问的未读文字及静态资源。用 Django URL 名反解地址，列表路由尚未接入时可用 `{% url 'messaging:list' as dm_list_url %}` 避免破坏其他页面。确保有 CSRF 令牌可供异步 POST 使用。
4. **接到 A1 后**，用真实片段替换本地样例。不要改 A 的模板、服务或模型。若节点不符，按下表交回 A 修正。

## 读写规则

- 统计只认 `recipient=request.user, read_at__isnull=True`，按 `conversation_id` 分组。总数等于消息数，不是会话数。客户端不能指定统计对象。
- 先验证本人参与该会话，且 `through_id` 指向该会话中实际存在的消息。用一次条件更新限定本会话、本人收件、尚未读且 `id__lte=through_id`，赋值 `timezone.now()`。重复提交不得覆盖首次阅读时间。
- 首次加载、切回前台及前台每 10 秒刷新。普通页只查统计。列表页刷新列表片段后填入各行未读数，零条隐藏。详情页首屏及后续片段成功展示后提交已读，以返回的统计更新红点。无消息时仅查统计。
- 页面隐藏时暂停更新，提交已读前再次确认仍可见。避免请求重叠和旧响应覆盖新状态。替换片段不得清除输入框、错误提示或打断历史阅读。失败时保留原状态，下次再试。不得从页面发送新私信或调用原站内通知已读接口。

## 独立验收

| 编号 | 操作 | 预期 |
| --- | --- | --- |
| B-01 | 用示例响应打开普通页和列表页，再返回空统计 | 顶部有可读的未读提示，列表分别为 2 和 1。仅看列表不标已读。清零后红点消失 |
| B-02 | 用测试库建样例记录，另加乙发出的消息 | 乙总数仍为 3，甲、丙看不到乙的统计 |
| B-03 | 会话 11 展示到 102，甲又发送 104，乙两次提交 102 | 只更新 101、102，首次阅读时间不变，103、104 仍未读 |
| B-04 | 第三人提交会话 11，或乙提交会话 11 配消息 103，或绕过 CSRF | 拒绝更新。GET 不能标已读。未登录无法查询 |
| B-05 | 让标签页隐藏、片段加载失败、登录过期，再切回正常前台 | 隐藏或失败时无误读。恢复后刷新，正常网络下下一轮轮询能看到新会话和消息 |
| B-06 | 保留一条未读业务通知，读完全部私信，再反向验证 | 两套未读状态互不影响。管理员查看不会触发用户端已读提交 |

从 `campus-market/` 运行以下检查。B-01、B-05 另记录浏览器实测结果，注明使用样例还是真实页面。

```powershell
uv run python manage.py check
uv run python manage.py test apps.messaging.tests.test_unread
```

交付提交号、接口测试结果及红点从出现到消失的验证记录。

## A 与 B 的页面和 HTTP 接口

所有路径均位于 `/messages/`，路由名加前缀 `messaging:`。表单参数中的编号均为正整数。页面由 A 渲染，B 仅替换约定区域，禁止双方各写一套聊天模板。

| 负责人 | 方法、相对路径和路由名 | 输入与成功结果 |
| --- | --- | --- |
| A | GET 空路径 `list` | 本人的会话列表，按末条消息 ID 降序 |
| A | GET / POST `items/<int:item_id>/` · `start` | GET 显示首发表单，已有会话则跳转详情。POST 只交 `body`，成功 302 到对应详情 |
| A | GET / POST `<int:conversation_id>/` · `detail` | GET 返回本人对话，POST 只交 `body`，成功 302 回详情 |
| B | GET `unread/` · `unread` | 返回本人收到且未读的消息总数与各会话数量 |
| B | POST `read/` · `read` | 表单 `conversation_id`、`through_id`。成功返回更新后的同格式统计 |

B 的两个接口均返回 JSON，例如 `{"total":3,"by_conversation":{"11":2,"12":1}}`。键为字符串，仅列有未读的会话。清零时返回 `{"total":0,"by_conversation":{}}`。未登录请求返回 401，禁止访问返回 403，编号格式错误返回 400，非本人会话或锚点消息不属于该会话返回 404，错误方法返回 405。脚本按状态码处理，不依赖错误正文。

A 的列表和详情 GET 支持 `?fragment=1`，仅返回对应根节点的 HTML，和首屏共用同一模板。首版返回完整列表或完整历史。A 在页面上提供下列节点，B 用它们识别当前页面并绑定刷新逻辑。

```html
<!-- 列表页，即使无会话也保留根节点。每个会话都有空的未读占位 -->
<div id="dm-list">
  <span data-dm-unread="11" hidden></span>
</div>
<!-- 详情页，编号取本次实际渲染的最后一条消息，空时省略 data-through-id -->
<div id="dm-thread" data-conversation-id="11" data-through-id="102">…</div>
```

输入表单、错误提示放在刷新区域外。B 在前台页面成功展示详情后才提交该节点的编号。即使 104 在请求途中到达，提交 102 也不能读掉 104。页面请求未登录跳转登录，非参与者访问返回 404。刷新遇到重定向、失败或缺少预期节点时不替换、不标已读。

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
