# D · DeepSeek 辅助审查

负责教师本人从班级总览打开作品，点击“DeepSeek 辅助审查”。这里的模型候选独立保存，不修改 B 的本地规则结果、教师决定、问题解决状态或统计。

## 现在能验证什么

在 `document-review/` 目录运行以下命令。使用 Python 3.13 和项目锁定的 Django，无需新增 API SDK 或密钥。

```powershell
uv sync --locked
uv run --locked python -m ai_review.check_d
uv run --locked ruff check ai_review
uv run --locked ruff format --check ai_review
```

自测使用内存数据库、真实的版本模型和控制台身份校验。请求发送给模拟连接，覆盖确认、身份限制、版本绑定、重复请求、引用检查、返回内容转义、错误和单次调用上限。模拟回包不证明真实模型效果、账户可用性或网络连通性。

## 业务边界

1. 只有本班负责教师本人可以查看和发起。缺少身份中间件、学生、其他教师和管理员代操作均拒绝。打开或刷新页面、上传、重新提交和本地规则重试都不会触发 API。
2. 选择一个已保存版本，核对原文和授权。每次独立勾选发送及费用确认，提交有效表单后最多请求一次。确认绑定会话、教师及版本，打开新确认页会使本会话的旧表单失效。重复提交由数据库唯一约束兜底。超时可能已计费，系统不会自动重试。
3. 发送固定审查指令、匹配的内置模板（自定义标准使用通用检查）、提取文字与片段序号，不附原件、文件名、账号字段或班级信息。**正文自身可能包含个人信息**。实际启用前确认文档外发授权、服务方数据处理要求及预算。建议先用虚构文本。
4. 本轮工程限制为片段序号和正文组成的紧凑 JSON 编码后最多 120,000 个 UTF-8 字节，包含 JSON 结构，不包含固定提示词。整份超限即停止，不截断、不拆成付费子请求。该值与 A 的 20 MiB 文件上限不同。输出上限 4,096 tokens，HTTPS 套接字超时 60 秒。
5. 检查章节、模糊表述、验收、术语、逻辑冲突、证据不足、边界遗漏和内容重复。缺项仅可引用匹配的内置章节，术语问题引用双方用词，冲突与重复须提供两个不同片段。引用片段不存在、引文不匹配、响应截断或内容为空均记失败，不显示成功零问题。程序只能核对引用是否存在，语义仍由教师判断。
6. 本机保存版本、教师、确认编号、时间、请求模型名、成功响应的模型标识、候选或失败提示。未保存密钥或整份 API 响应。服务端返回的标识可能仍是别名，不能据此推断具体部署版本。

## 集成接口

- 依赖 A 的 `submissions.DocumentVersion` 与 `submissions:detail`，C 的 `test_console.api.can_review`、`audit` 及身份中间件。D 的初始迁移依赖 `submissions.0001_initial`。禁止在正式运行环境加载 `parallel_checks`。
- 应用已登记为 `ai_review`，挂载 `path("ai-review/", include("ai_review.urls"))` 并迁移。教师作品页按 `ai_review:work` 和 `work_id` 反查链接，选版使用 `?version=2`。代操作访问会被拒绝并记录审计。
- 按 [DeepSeek 官方调用说明](https://api-docs.deepseek.com/zh-cn/) 使用 `deepseek-flash`，POST 到 `https://api.deepseek.com/chat/completions`。参见 [JSON 输出](https://api-docs.deepseek.com/zh-cn/guides/json_mode/) 与 [实时计费规则](https://api-docs.deepseek.com/zh-cn/quick_start/pricing/)。

## 按需启用

在启动 Django 的本机 PowerShell 7 会话配置。默认关闭。只在本机录入密钥，不要把它发到聊天或提交到仓库。

```powershell
$env:DEEPSEEK_API_KEY = Read-Host "DeepSeek API Key" -MaskInput
$env:DEEPSEEK_REVIEW_ENABLED = "1"
uv run --locked python manage.py runserver 127.0.0.1:8001
```

停止服务后关闭该终端即可清除会话设置。第一次真实测试时，用已授权的虚构文档核对教师确认页、API 账单、返回标识、原文锚点与本地规则结果独立性。
