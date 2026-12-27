# 明鉴 · Model Quality Guard

[技能入口](skills/model-quality-guard/SKILL.md) · [中英双语核心](skills/model-quality-guard/references/core.md) · [验证与评测](evaluation/README.md) · [MIT](LICENSE)

让助手在交付前复核原始要求、边界和回退。普通任务只需读入口，不额外扫描环境、运行技能测试或联网查版本。只有在确实需要时才核查模型证据、运行版本或排队状态。

> $model-quality-guard 修复这个函数。保留已有用例，用一个边界值重测，并告诉我还有哪些情况未验证。

## 安装与使用

1. 从 [项目仓库](https://github.com/yingzao-studio/model-quality-guard) 选定可信的分支或提交，下载源码或在已有 Git 环境中克隆。评审中的改动需选择对应 PR 分支。先检查源码。
2. 只复制 [skills/model-quality-guard](skills/model-quality-guard) 到用户级 `~/.agents/skills/model-quality-guard`。不要把整个仓库或外层 ZIP 直接放进技能目录。升级前先把旧版备份到搜索目录之外。
3. 打开 Codex 新会话并输入 `$model-quality-guard`，或在技能列表中选择「明鉴」。如未刷新，请重启客户端。[官方技能文档](https://learn.chatgpt.com/docs/build-skills)

在其他助手中，可粘贴双语核心的对应语言段落。无兼容 Python 时可手工复核。其他平台能否自动发现技能及执行工具需单独验证。

## 四级型号证据

> $model-quality-guard 目标为 6.3 Astra。核对当前选择与同条报告。蓝色正常工作并复核，出现冲突先告诉我受影响的步骤。

|状态|可见依据|下一步|
|---|---|---|
|🟢 一致|可信的同条型号报告匹配，且没有未解决的冲突|正常工作，仅说明该条报告一致|
|🔵 已选择|当前选择匹配，缺逐条报告且无冲突|正常工作并用反例复核。仅用户要求严格模式时才暂停依赖项|
|🟡 存疑|改派未解决、证据含糊、当前选择冲突或明确受限|保留进度，提示原因并核对证据，暂缓依赖项|
|🔴 不符|可信的同条报告明确显示另一个型号|指出差异，暂停依赖项，不推断原因|

只看到匹配的默认配置时暂不判色。出现多个信号时优先考虑红、黄、绿、蓝。同一冲突只提醒一次。未受影响的工作继续进行。技能不能认证材料来源或证明实际服务端路由。

**从 1.1 升级**　脚本返回 `0` 也可能是普通蓝色。需要确认同条报告一致的程序应核对 `evidence_status == "green"`。查看[判定与提醒](skills/model-quality-guard/references/adapter.md#模型发布与型号判读)和[结构化证据核对](skills/model-quality-guard/references/adapter.md#结构化证据核对)。该功能仅处理已获准且脱敏的可见元数据，无需额外连接或令牌。

## 官方用量与子代理

> $model-quality-guard 核查当前 Codex 聊天的型号。能只读核对就自动查，无法查询请提示一次。把主助手、子代理和整段聊天的统计分开说明。

先核对主会话的选择、逐条报告与改派通知。用量只查使用者本人已有的授权登录。先独立确认主会话，一旦账号或工作区有冲突就停查。优先用已授权的单聊天只读能力，否则按[接入条件](skills/model-quality-guard/references/adapter.md#核对聊天用量)使用内置 Windows 查询器。无法核实时先看本聊天标题栏的 View usage，或在 Codex 桌面查看 **Settings → Usage & billing → Analytics → Top chats**，若可用，展开当前聊天。只提供型号即可，请隐藏账号、费用与其他聊天。

[OpenAI 用量说明](https://help.openai.com/en/articles/20001516-managing-usage-with-gpt-6-astra-in-chatgpt-and-codex) 说明 Top chats 统计包含整段历史和子代理。Usage history 中的 By model 范围更大。两者都不能确定某一条主回复的执行型号。即便整段只列出另一个型号，也不改变主助手判色。角色不明就保留未知。

**1.4 新增**　宿主确认使用者授权和主聊天归属后，`route.py --current-usage` 在原有目标与选择参数上附加一次查询。无目标时可用 `current_usage.py --current-main`。两者择一。只通过已核验构建的 Codex App Server 调用 [account/usage/read](https://github.com/openai/codex/blob/rust-v0.169.0/codex-rs/app-server-protocol/schema/typescript/v2/GetAccountTokenUsageParams.ts)，请求必须带当前线程 ID。使用 CLI 的当前登录，不要求提供密钥、账号或线程号。只输出脱敏型号与状态，不回退到账户查询。

服务可能返回 `threadUsage: null`。权限不足和记录不可用都可能产生空值，不能据此判断用量、登录错误或降档。提示一次，蓝色继续工作。内置路径目前只核验过 Windows 的一个官方 CLI 构建。不同版本先复核文件与协议，其他宿主可用只读回调或脱敏输入。详见[接入示例与限制](skills/model-quality-guard/references/adapter.md#核对聊天用量)。

## 使用边界

|任务|处理方式|
|---|---|
|日常验收|对照原条件做定向检查，保留旧项，标明失败与未知。|
|指定型号|默认区分配置、会话选择、同条报告和改派通知。只有明确要求才启用严格模式。|
|CLI 排查|分别查看 CLI、运行中服务、官方最低门槛和正式发行。访问失败时保留未知。|
|高峰与排队|保留进度、查原操作，避免重复提交。单独的 429 不能证明降档。|
|维护技能|审核源码、检查清单、跑完整回归、对照任务结果，并保留回退副本。|

脚本解释输入，无法独立认证其来源或查看后台路由。技能不能改变模型、锁定服务端、绕过队列或消除容量限制。不会自动安装程序、修改登录或创建监控。详见 [适配说明](skills/model-quality-guard/references/adapter.md)。

## 验证

从仓库根目录使用可信的 Python 3.10+，仅依赖标准库。先审代码，再运行以下命令。

```text
python -I -B tools/verify.py
```

命令先检查文件摘要，再在隔离的缓存路径中运行全部用例，检查 1,620 种证据组合和 1,568 种角色与用量组合，最后重放 1.1 版已复核的固定任务答案。不登录、不联网、不提交模型请求。自检适用于发现文件漂移和部分风险，不能替代独立安全审计。评测样本很小，不能据此宣称模型能力提升。

## 地址与版本

- 本项目的 [仓库主页](https://github.com/yingzao-studio/model-quality-guard) 和 [版本记录](CHANGELOG.md)。
- 上游 [OpenAI Codex](https://github.com/openai/codex)、[最新正式版入口](https://github.com/openai/codex/releases/latest) 与 [CLI 官方更新记录](https://learn.chatgpt.com/docs/changelog?type=codex-cli)。核对正式版时请检查跳转目标、发布类型和日期，单个 Git 标签不足以证明已正式发行。
- 如需反馈，请通过 [项目 Issues](https://github.com/yingzao-studio/model-quality-guard/issues) 提供脱敏的复现步骤、期望和实测结果。请勿附凭据、私人路径或会话记录。

## English

Copy only `skills/model-quality-guard` into `~/.agents/skills/` and invoke `$model-quality-guard`. For plain chat, paste the English section of the [portable core](skills/model-quality-guard/references/core.md). Review the code before running `python -I -B tools/verify.py` from the repository root. The checks run offline. Optional live checks use only the current user’s authorized CLI session and require a host-verified main chat. A null usage result remains unknown. See the [adapter](skills/model-quality-guard/references/adapter.md#核对聊天用量) for the reviewed Windows build and other host options. Top chats may include subagents and older turns. Chat and account totals never determine a main response's evidence level. Blue permits normal work with review, unless strict mode is requested. Check the evidence_status field for green when a matching response report is required. A selected model, an observed version or a benchmark score cannot prove backend routing or a general improvement in model capability.
