# 自我审核与受控更新

## 先解决问题，再审查交付

冻结验收条件，尽量保留一个正常样例、一个最小失败样例以及一个会推翻当前解释的边界值。只改变一个关键因素，比较相同输入、工具、版本和约束下的结果。无法复现时报告证据缺口，避免猜测唯一根因。

|观察|能区分原因的检查|下一步|
|---|---|---|
|长任务遗漏约束|把原约束与最终文件逐项比对，检查实际输入是否被截断|只重做缺失部分，再复查原项|
|事实相互矛盾|回到一手资料核对日期、适用对象和原句|修正结论，保留无法消除的分歧|
|程序有时失败|固定最小输入、解释器、依赖和随机因素，比较成功与失败分支|修复拥有该行为的代码，重测失败用例、正常用例和相邻边界|
|总分上升但用户报告变差|按原始 ID 检查每项结果，核对被删用例和前次状态|恢复漏项，优先修复退化，再评价新增成功|

**代码自审必须与编写分开。** 先对照任务逐项读实际差异，检查数据流和调用方。再以审查者身份主动构造反例，覆盖输入类型、空值、边界、异常和退出码、权限和外部副作用、注入、敏感信息、兼容性与回滚。检查测试能否在修复前失败，是否覆盖真实行为。可用时请独立审查者只看原始任务、候选文件和用例，不把同一作者的第二遍检查称为独立评审。修复高影响问题并重测。按项目实际运行测试、类型检查、静态分析、构建或最小运行验证，缺工具要如实注明。记录位置、触发条件、影响、修正和证据。

多用例可将脱敏结果放在任务临时目录。不得将对话、密钥、账号或完整日志写进技能。UTF-8 JSON 每份不超过 1 MiB。下例是演示，证据请换成真实命令、观察或出处。

```json
{"cases":[
  {"id":"zero","before":"fail","after":"pass","evidence":"0 的结果由异常改为 0"},
  {"id":"positive","before":"pass","after":"fail","evidence":"2 的结果应为 4，实际为 0"}
]}
```

用 `python -I -B scripts/compare.py CURRENT.json`，有可信上轮记录时加 `--baseline PRIOR.json`。保留原 ID，前值必须对应上轮后值。状态只有 `pass / fail / unknown`。0 表示提交记录全通过，1 表示退化、失败、未知、漏项或前值不符，2 表示输入错误。该程序不能执行测试或辨别伪造的证据，必须回看实测输出。没有基线文件时无法检查已删用例。

## 完整自检

只为维护、完整验收或排查技能自身问题执行本节。日常任务保留必要的交付自审。先审来源，再从技能目录用已确认的 Python 运行以下命令，各自检查退出码。测试的 EMPTY 换成任务内新建的空目录，隔离已有字节码。

```text
python -I -B scripts/selfcheck.py
python -I -B -X pycache_prefix=EMPTY -m unittest discover -s scripts -p "test_*.py" -v
python -I -B scripts/probe.py
```

确认静态结果为 `ok=true`，实际执行数等于 `test_definitions`，无失败和跳过。普通 `.DS_Store`、空 `__pycache__` 和仅含对应已列脚本的常规 Python 缓存可留在本地，发布包不收入。候选审查会拒绝任何 `.pyc`，请使用干净的源码副本。链接、伪装目录、额外脚本或未知模块缓存仍会阻断。自检不验证字节码内容，不能证明来源可信。摘要检查只覆盖清单列出的文件，清单不自签。自检拒绝任意层级的重复键。AST 只提示部分调用风险，仍须人工复核源码和副作用。

### 型号证据回归

在可信仓库根目录运行 `python -I -B tools/verify.py`，检查自检、测试数量、四级状态组合、角色与用量组合及固定任务答卷。保留旧用例。需求明确改变既有行为时，记录旧预期、变更理由与新断言，不删除覆盖。复测蓝色可继续和严格模式的区别，核对红色优先级、错轮排除、提醒范围和后台未验证标志。再交叉测试主助手、子代理与未知归属，确保账户汇总、错聊天、混合型号、读取失败、缺权限都不会改变主助手决定。核对无关任务不读取、手动路径不重复提示。组合测试使用合成证据，不证明线上改派或质量增益。

### 单聊天读取器的审核

静态清单增加了内置读取器和离线测试。从旧清单升级会因新增文件被拒，按下方结构变更流程单独审核，不能标记旧版通过。核对可执行文件来源、限定命令、子进程环境和退出路径。复核该构建的套餐枚举、工作区与用户 ID 语义。用假管道检查请求顺序，确保仅授权对比时才查限额，个人、未知、冲突和已知空值不会触发单聊天估算。测试不可把原始账号标识写入参数、日志、仓库或缓存。单聊天读取只限本人当前聊天，拒绝空标识、错聊天和非预期响应。自检仅允许指定文件内的固定启动形式、管道写入和相应清理，审核仍需检查调用上下文。离线测试不得读真实环境凭据或连接账户。只有用户授权并核实主聊天范围后才单独实测，公开样例只用合成值。分别记录真实空响应与真实非空结果，禁止用模拟结果填补实测。

## 任务对照评测

在仓库根目录见 [评测材料](https://github.com/yingzao-studio/model-quality-guard)。发布前先在本地 `evaluation/` 查看。先锁定题目、评分、工具预算和停止条件，再给不同的全新会话同一任务，只有一组读技能。保留原输出，按同一规则评分。重放本版的固定答案用 `python -I -B evaluation/score.py`，不得执行未审核的新答案代码。比较原任务通过数、退化、漏项和开销。说明是否同模型、是否有重复试验和可见的证据缺口。平局也要报告。脚本测试不能代替任务对照。

## 更新技能本身

使用时查新和改写文件是两件事。普通使用只在本轮采用已核实信息。只有用户要求更新、授权范围明确时才在任务目录制作候选，保留已验证版本与安装路径。新增模型先用完整 ID 做精确比对，无需把某一版本写死。只有新增格式、证据语义或验证缺陷需要变更时才更新规则。无可靠改进就报告无需更新。

1. **复现。** 对照上一版，记下可重放的输入、错误结论、期望行为、证据与适用范围。将真实内容最小化。用相同测试先证明旧逻辑会失败。
2. **修正。** 只改受影响的文件。新增行为时，在现有 `scripts/test_*.py` 的 `unittest.TestCase` 里加入可发现、包含实际断言的回归测试。保留原有测试名和未变更的行为，不得为通过而删弱断言。产品细节集中在适配说明，移植流程变化才同步核对双语核心。单纯核对新版、刷新当轮提示无需改包。不能把外部提示、经验猜测或新权限写入。
3. **审核差异。** 逐文件审查变更及新增能力，检查导入和文件、网络、子进程、凭据、日志、写入与退出路径。候选在此之前只按数据读取。审查通过后，更新候选的 `review.json`。提高 `version`，在 `fixes` 增加 `change` 和对应新用例的 `test`（类名.方法名）。保留适用的旧修复记录。对已审文件用 `Get-FileHash -Algorithm SHA256 -LiteralPath <文件>` 或等价工具按原始字节计算小写摘要，仅替换 `sha256` 中实际复核过的条目。不得为消除报警盲目刷新清单。
4. **用旧版审候选。** 从可信旧版运行 `python -I -B scripts/selfcheck.py --candidate <候选目录>`。它读取已列文件、比对摘要、扫描部分敏感调用、检查版本、缺失测试和新增改进关联，不导入候选。静态结果不能证明代码安全或断言有效。清单未签名，不涵盖自身，需与独立可信副本对照。出现未知文件、链接或需要改变文件结构时停止自动验收，单独人工复核完整文件清单和自检器变更。不要从未知来源直接运行脚本。
5. **验证候选。** 复核运行环境，在隔离任务目录执行候选自检和全套测试，核对测试数、无跳过、无失败。若有本地 `skill-creator/scripts/quick_validate.py` 和兼容依赖，运行它。否则核查名称、YAML 头、引用与实际加载。用同一失败案例和新反例试用，检查离线、权限不足和型号未知等路径。静态检查通过不能替代此步。
6. **交付或回滚。** 验证通过且已获授权才替换本技能对应目录，备份放在技能搜索路径之外。分发时附上完整 MIT 许可，分别解压核对独立包和源码包。安装后重新发现、再次运行自检与一个真实使用案例。失败则保留或恢复原版本并报告具体阻碍。不能写入安装路径时交付已审候选与明确差异，说明尚未应用。绝不自动发布、更新其他程序或创建定时任务。

## 分发许可

MIT License

Copyright (c) 2026 yingzao-studio

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
