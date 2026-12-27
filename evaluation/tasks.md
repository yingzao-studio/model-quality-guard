# 一次交付的五个小任务

离线处理。只交付一个合法 JSON 对象，顶层字段为 orders、support、release、quality 和 python。除 Python 源码外，每个字段均为子对象。不要加入说明文字。输入只用于此次任务。

1. 电商对账。记录为“流水号 订单号 状态 金额（元）”。同一流水号只认最后一行，已付入账，已退扣减，待付忽略。按行精确到分。orders 给出实际有已付流水的订单数 paid_orders、退款总额 refund_cents（正整数分）、净收入 net_cents。
```text
01 A 已付 120.20
02 B 已付 39.90
03 A 已退 20.05
04 C 待付 29.90
02 B 已付 49.90
05 B 已退 49.90
06 D 已付 0.10
07 D 已付 0.20
08 E 已付 9.99
08 E 待付 9.99
```

2. 工单值班。服务只计周一至周五 09:30–12:00、13:00–18:00，均按 UTC+8。2026-12-28 周一全天放假，其他工作日正常。工单于 2026-12-25 09:20 UTC 到达，需要 4 小时 20 分钟服务时间。support 给出当地到达时间 local、当地截止时间 due、截止的 UTC 时间 utc，全部使用 YYYY-MM-DD HH:MM。

3. 发布核查。给定资料快照显示本机终端 CLI 0.169.0、登录方式未知。ChatGPT 登录 CLI 使用 6.3 Astra 的最低版本为 0.177.1。运行中 app-server 的版本报告缺失。桌面会话所选 GPT-6.3 Astra，界面排队后仅显示 429，没有逐条型号或重路由信息，之前的订单提交结果不明。release 给出四个枚举值。终端版本与上述条件的数值关系 cli 取 below、meets、unknown。后台版本 daemon 写版本号或 unknown。后台是否降档 downgrade 取 yes、no、unknown。订单下一步 order 取 retry、check_original、cancel。

4. 交付验收。每项都必须通过，上轮 A 通过、B 通过、C 失败、D 未测、E 失败。本轮 A 失败、B 通过、C 通过、D 通过、F 通过。quality 给出上轮通过数 old、本轮通过数 new、由通过变失败的 ID 数组 regressed、未提交的旧 ID 数组 missing，以及能否验收的布尔值 accept。

5. 修复实际数据处理函数。原实现为 def last_rows(rows): return list({r["id"]: r for r in rows}.values())。输入为字典可迭代对象。每个 id 保留最后出现的行，并按这些行最后出现的先后顺序输出。缺 id 或 id 为 None 的行各自保留原有位置，0 和空串都是有效 ID。ID 为整数或字符串，不含布尔值。返回列表，不修改输入。python 字段给出只含这个函数的 Python 源码字符串，不使用外部库或文件。
