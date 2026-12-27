# 明鉴 · Model Quality Guard

[技能入口](skills/model-quality-guard/SKILL.md) · [中英双语核心](skills/model-quality-guard/references/core.md) · [验证与评测](evaluation/README.md) · [MIT](LICENSE)

让助手在交付前复核原始要求、边界和回退。普通任务只需读入口，不额外扫描环境、运行技能测试或联网查版本。只有在确实需要时才核查模型证据、运行版本或排队状态。

> $model-quality-guard 修复这个函数。保留已有用例，用一个边界值重测，并告诉我还有哪些情况未验证。

## 安装与使用

1. 从 [项目仓库](https://github.com/yingzao-studio/model-quality-guard) 选定可信的分支或提交，下载源码或在已有 Git 环境中克隆。评审中的改动需选择对应 PR 分支。先检查源码。
2. 只复制 [skills/model-quality-guard](skills/model-quality-guard) 到用户级 `~/.agents/skills/model-quality-guard`。不要把整个仓库或外层 ZIP 直接放进技能目录。升级前先把旧版备份到搜索目录之外。
3. 打开 Codex 新会话并输入 `$model-quality-guard`，或在技能列表中选择「明鉴」。如未刷新，请重启客户端。[官方技能文档](https://learn.chatgpt.com/docs/build-skills)

在其他助手中，可粘贴双语核心的对应语言段落。无兼容 Python 时可手工复核。其他平台能否自动发现技能及执行工具需单独验证。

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

命令先检查文件摘要，再在隔离的缓存路径中运行全部用例，最后重放已复核的固定任务答案。不登录、不联网、不提交模型请求。自检适用于发现文件漂移和部分风险，不能替代独立安全审计。评测样本很小，不能据此宣称模型能力提升。

## 地址与版本

- 本项目的 [仓库主页](https://github.com/yingzao-studio/model-quality-guard) 和 [版本记录](CHANGELOG.md)。
- 上游 [OpenAI Codex](https://github.com/openai/codex)、[最新正式版入口](https://github.com/openai/codex/releases/latest) 与 [CLI 官方更新记录](https://learn.chatgpt.com/docs/changelog?type=codex-cli)。核对正式版时请检查跳转目标、发布类型和日期，单个 Git 标签不足以证明已正式发行。
- 如需反馈，请通过 [项目 Issues](https://github.com/yingzao-studio/model-quality-guard/issues) 提供脱敏的复现步骤、期望和实测结果。请勿附凭据、私人路径或会话记录。

## English

Copy only `skills/model-quality-guard` into `~/.agents/skills/` and invoke `$model-quality-guard`. For plain chat, paste the English section of the [portable core](skills/model-quality-guard/references/core.md). Review the code before running `python -I -B tools/verify.py` from the repository root. The checks run offline. A selected model, an observed version or a benchmark score cannot prove backend routing or a general improvement in model capability.
