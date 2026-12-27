# 明鉴 · Model Quality Guard

[技能入口](skills/model-quality-guard/SKILL.md) · [中英双语核心](skills/model-quality-guard/references/core.md) · [验证与评测](evaluation/README.md) · [MIT](LICENSE)

让助手在交付前复核原始要求、边界和回退。普通任务只需读入口，不额外扫描环境、运行技能测试或联网查版本。只有在确实需要时才核查模型证据、运行版本或排队状态。

> $model-quality-guard 修复这个函数。保留已有用例，用一个边界值重测，并告诉我还有哪些情况未验证。

## 安装与使用

本份源码对应 **1.8.1**，以技能内 `review.json` 的版本为准。下载附件时先核对可信来源的 SHA-256。独立包 `model-quality-guard-v1.8.1.zip` 解压后直接使用含 `SKILL.md` 的目录，保留所附 MIT 许可。完整源码包多一层 `skills/`，另含评测与仓库验证工具。

1. 从 [项目仓库](https://github.com/yingzao-studio/model-quality-guard) 选定可信的分支或提交，下载源码或在已有 Git 环境中克隆。评审中的改动需选择对应 PR 分支。先检查源码。
2. 使用源码时，只复制 [skills/model-quality-guard](skills/model-quality-guard) 到用户级 `~/.agents/skills/model-quality-guard`。不要把整个仓库或外层 ZIP 直接放进技能目录。升级前先把旧版备份到搜索目录之外。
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

**先核对主助手，再按套餐查用量。** 只使用本人已授权的当前登录。核实主聊天后，优先使用可隔离本聊天的官方摘要。若还需识别套餐，内置查询器调用 `account/read`，明确不主动刷新登录。

|情形|默认行为|
|---|---|
|主助手逐轮改派|[逐轮核查](skills/model-quality-guard/references/adapter.md#逐轮核查改派)支持已授权、已脱敏的通知投影。只读历史无法回放瞬时通知。无事件源时明确标为无法核实。子代理与历史轮次不影响当前主助手判色。|
|只查本聊天|使用 [单聊天限制](skills/model-quality-guard/references/adapter.md#只核对本聊天) `--current-chat-only`。在调用前排除多聊天列表和范围不明的读取器，不再查询账户、引导打开列表或用汇总数据推断主助手执行型号。|
|个人套餐|跳过 CLI 单聊天估算。优先查找获准的 [Top chats](https://help.openai.com/en/articles/20001516-managing-usage-with-gpt-6-astra-in-chatgpt-and-codex) 摘要。区分未接入、无结果和返回错聊天。仅在允许查看多聊天列表且入口可见时提示手动入口，包括 [CLI 的 Chats 视图](skills/model-quality-guard/references/adapter.md#个人套餐的可用入口)。|
|本版明确支持的组织套餐|只尝试一次带当前线程标识的估算请求。若为空，同任务复用结果，必要时用 `--prior-null` 抑制再次估算。|
|其他套餐、新枚举、未知环境|报告未核实，跳过估算。不同 CLI 版本重新核对协议和套餐适用范围。|
|账号或工作区存在冲突|停止用量核查，不切换登录，不影响主助手的独立判定。|

> $model-quality-guard 用官方只读方式核对当前桌面端与 CLI 的工作区和用户身份。按套餐选择可用入口，不重复请求空值。蓝色继续工作。

**核对两端需要可信的宿主接入。** 只有在获准比对用量范围时，才用私有管道向 `--desktop-stdin` 提供最小桌面摘要。CLI 只比对必要字段，不输出邮箱、标识、额度或费用。相同的用量账户不能证明同一登录人。缺少独立用户标识时报告未知。不能安全取得桌面快照时不声称两端已核对。

[接入条件、命令和字段](skills/model-quality-guard/references/adapter.md#核对聊天用量) · [官方账号字段定义](https://github.com/openai/codex/blob/rust-v0.169.0/codex-rs/app-server-protocol/schema/typescript/v2/GetAccountResponse.ts)。内置连接器仅核验了 Windows 的一个签名 CLI 构建。其他平台可用授权的宿主回调或手动核查。Top chats 可能包含子代理与历史工作。账号信息、整段用量和 By model 都不能确认主助手本轮的执行型号。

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

脚本使用 Python 3.10+ 标准库。先核对来源和代码。仅有独立包时，在含 `SKILL.md` 的目录运行 `python -I -B scripts/selfcheck.py`，再按[完整自检](skills/model-quality-guard/references/review.md#完整自检)复测。完整源码包从含 `tools/` 的仓库根目录运行以下命令。

```text
python -I -B tools/verify.py
```

命令先检查文件摘要，再在隔离的缓存路径中运行全部用例，检查 1,620 种证据组合和 1,568 种角色与用量组合，最后重放 1.1 版已复核的固定任务答案。不登录、不联网、不提交模型请求。自检适用于发现文件漂移和部分风险，不能替代独立安全审计。评测样本很小，不能据此宣称模型能力提升。

## 地址与版本

- 本项目的 [仓库主页](https://github.com/yingzao-studio/model-quality-guard) 和 [版本记录](CHANGELOG.md)。
- 上游 [OpenAI Codex](https://github.com/openai/codex)、[最新正式版入口](https://github.com/openai/codex/releases/latest) 与 [CLI 官方更新记录](https://learn.chatgpt.com/docs/changelog?type=codex-cli)。核对正式版时请检查跳转目标、发布类型和日期，单个 Git 标签不足以证明已正式发行。
- 如需反馈，请通过 [项目 Issues](https://github.com/yingzao-studio/model-quality-guard/issues) 提供脱敏的复现步骤、期望和实测结果。请勿附凭据、私人路径或会话记录。

## English

For the standalone ZIP, use the folder containing `SKILL.md` and run `python -I -B scripts/selfcheck.py` there after review. For a source checkout, copy only `skills/model-quality-guard` into `~/.agents/skills/` and invoke `$model-quality-guard`. For plain chat, paste the English section of the [portable core](skills/model-quality-guard/references/core.md). Review the code before running `python -I -B tools/verify.py` from the repository root. The checks run offline. Optional live checks use only the current user’s authorized CLI session and require a host-verified main chat. Personal and unknown plans skip the CLI thread estimate. Bind the main chat independently before passing a scoped reader. Use `--turns-stdin` for host-projected reroute notifications. Historical gaps stay unknown and prior turns do not grade the current turn. For a single-chat restriction, use `--current-chat-only`. It excludes account queries and the multi-chat CLI analytics view before collection. The host supplies the active selection or response evidence. Compare usage workspace IDs and user IDs separately. Missing identity evidence remains unknown. Never retry a null estimate in the same context. See the [adapter](skills/model-quality-guard/references/adapter.md#核对聊天用量) for the reviewed Windows build and other host options. Top chats may include subagents and older turns. Chat and account totals never determine a main response's evidence level. Blue permits normal work with review, unless strict mode is requested. Check the evidence_status field for green when a matching response report is required. A selected model, an observed version or a benchmark score cannot prove backend routing or a general improvement in model capability.
