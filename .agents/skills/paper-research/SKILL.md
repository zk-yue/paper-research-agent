---
name: paper-research
description: 用本地 Paper Research Agent 检索学术论文、分析指定届次的会议论文集与研究热点、追踪一篇 benchmark 的后续实验结果、基于论文生成综述，或构思机器人研究想法并查重。对话和项目网页可继续同一研究任务。
---

在本项目根目录运行 `.venv/bin/paper-research-client`。下文以 `client` 代指该命令。后端默认在 `http://127.0.0.1:8000`。若未启动，在这个项目的虚拟环境中运行 `.venv/bin/python -m backend`，等待 `/api/health` 返回成功。自定义后端可通过 `PAPER_RESEARCH_URL` 指定。

- **发起检索**。用 `client submit "研究问题" --year-from YYYY` 提交一次；按用户的时间范围换算起始年份（含当年）。立即给出返回的任务 ID 和网页链接。用户只要求提交时，到此即可。用户要论文时，继续检查进度直至得到结果。
- **查看论文**。用 `client status TASK_ID` 检查阶段，运行中隔约 30 秒再查。结束后用 `client papers TASK_ID` 取带编号的列表，按请求选取并保留原编号、论文链接和入选理由。理由或证据缺失时如实说明；零篇时结合步骤详情和覆盖状态说明原因。
- **接着写综述**。沿用对话中的任务 ID 和先前展示的论文编号。例如，用户选第 1、3、5 篇时，运行 `client review TASK_ID --papers 1 3 5 --language zh`。可用 `--instructions` 传递写作要求；明确使用全部时用 `--all`。论文列表在检索过程中可能更新，按最终列表核对题名与编号。
- **导出**。保存返回的综述 ID。用 `client status TASK_ID` 查找对应的 reviews 条目，综述状态为 `done` 后，运行 `client export TASK_ID REVIEW_ID -o 文件.md` 并返回文件链接。检索和综述分别记录状态；遇到失败、中断或取消时，报告对应阶段和原因。
- **找回任务**。上下文缺少 ID 或提交时连接中断时，先用 `client list` 按主题找回任务，再用 `status` 找综述版本。存在多个可能匹配项时，让用户确认目标。后续查进度、选论文和导出都复用这些 ID。

## 会议论文集

- 输入会议和举办年份，例如 `client conference start CoRL 2026 --focus WAM --focus VLA`。每个 `--focus` 创建一个独立专题。用户只想看本届趋势时可省略选题。
- 用 `client status TASK_ID` 查目录、摘要覆盖量及各专题状态。用 `client conference trends TASK_ID` 读取本届报告，或 `client conference export TASK_ID -o trends.md` 导出。引用篇数与比例时注明统计分母和目录覆盖情况。
- 追加选题用 `client ideas start --task-id TASK_ID --focus "选题"`。用 `client ideas list TASK_ID` 核对每个选题的 Idea ID，沿用下方的 status、resume 和 export 命令。汇报时给出对应专题的会内论文、会外近邻和查重结论。

## 基准追踪

- 输入一篇 benchmark 论文、项目页或 arXiv 编号，例如 `client benchmark start https://univtac.github.io/ --year-from 2026`。起始年份只限制后续论文。
- 用 `client status TASK_ID` 查看已核对的篇数。完成后用 `client benchmark export TASK_ID -o benchmark.md` 导出对照。
- 只有名称和结果数字出现在同一段可用原文中的论文算作报告了结果。引用本身不算评测。高低比较对的是原文该任务已报告的最高数字，仿真和实机分开；对不上任务或场景时不要说谁超过了谁。引用篇数时说明施引总数、取回数量和全文覆盖。

## 研究构思

当用户明确希望充分调研时，用 `submit` 或 `ideas start --topic` 的 `--rounds 5` 给新主题分配最多五轮关键词检索，结合用户关心的年份设置 `--year-from`。已有任务继续复用其 ID。汇报候选时可从 `ideas status --full` 读取构思引用和查重引用，说明哪条原文启发了假设、哪些后续工作可能推翻它。读详细综述时结合逐篇证据表说明实验条件与仍未核实的比较。

- 有研究方向时运行 `client ideas start --topic "方向"`。已有研究任务时用 `client ideas start --task-id TASK_ID`，检索完成后可加 `--papers 1 3` 指定起点。用 `--focus "想验证的问题"` 收窄范围。保留任务 ID、Idea ID 和网页链接。若第二步未确认，用 `client ideas list TASK_ID` 找回作业。
- 用 `client ideas status TASK_ID IDEA_ID` 查看状态，正在检索或查重时隔约 30 秒再查。用户需要结果时持续跟进，直到完成或报告具体阻碍。展示至多三项入围候选，保留各自的候选 ID、最相近工作、关键区别、反对意见和最小实验。需要证据位置、原文等级和查询记录时加 `--full`。零入围时说明缺口和最值得继续核实的问题。
- 用户希望补查某一项时，运行 `client ideas extend TASK_ID IDEA_ID CANDIDATE_ID` 追加一轮；用户选定方向深入时，运行 `client ideas deepen TASK_ID IDEA_ID CANDIDATE_ID`。沿用刚展示的候选 ID。结合原文区分已知事实、待验证假设和录用前还缺少的证据。需要资源时注明依赖和可替代实验。
- 使用 `client ideas export TASK_ID IDEA_ID -o idea.md` 导出当前结果。取消和恢复分别用 `ideas cancel` 和 `ideas resume` 加上相同的任务 ID 与 Idea ID。
