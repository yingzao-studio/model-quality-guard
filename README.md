# 明鉴 · 模型与任务质检

可移植的 Codex / AI Agent Skill：帮助核对模型相关证据、复现任务问题、检查代码和验收结果，并在适用时做有限恢复。它改善检查流程，**不能**改变模型、保证配额或证明服务端路由。

## 安装到 Codex

将仓库中的 `skills/model-quality-guard` 目录复制到 Codex skills 目录：

- 默认：`~/.agents/skills/model-quality-guard`
- 自定义 `CODEX_HOME`：`$CODEX_HOME/skills/model-quality-guard`

PowerShell 示例（先克隆到临时目录；安装目标目录需尚不存在）：

```powershell
$repo = Join-Path $env:TEMP "model-quality-guard-source"
$skills = if ($env:CODEX_HOME) {
    Join-Path $env:CODEX_HOME "skills"
} else {
    Join-Path $HOME ".agents\skills"
}
git clone https://github.com/yingzao-studio/model-quality-guard.git $repo
$destination = Join-Path $skills "model-quality-guard"
New-Item -ItemType Directory -Force -Path $skills | Out-Null
Copy-Item (Join-Path $repo "skills\model-quality-guard") $destination -Recurse
```

安装后按 Codex 的 Skills 使用方式调用 `model-quality-guard`。技能脚本仅使用 Python 标准库；推荐 Python 3.10 或更高版本。

## 本地验证

在 `skills/model-quality-guard` 目录运行：

```text
python -I -B scripts/selfcheck.py
python -I -B -m unittest discover -s scripts -p "test_*.py" -v
python -I -B scripts/probe.py
```

`selfcheck.py` 做静态清单和摘要检查；单元测试使用合成输入，不访问模型服务。`probe.py` 只报告本地环境线索，不会联网、调用外部程序或修改配置。

## 内容

- `SKILL.md`：入口和使用边界
- `references/`：可移植核心、宿主适配及审核流程
- `scripts/`：只读探测、路由标签核验、恢复建议、记录比较和自检
- `agents/openai.yaml`：界面元数据

## 许可证

本项目采用 MIT License，详见 [LICENSE](LICENSE)。

---

# Model Quality Guard

A portable Codex / AI Agent skill for evidence-aware model checks, task reproduction, code review, acceptance verification, and bounded recovery. It improves the checking process; it cannot change model routing, guarantee quota, or prove a provider's backend route.

See the Chinese sections above for installation and validation instructions. The skill scripts use only the Python standard library.
