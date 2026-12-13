<div align="center">

# Paper Research Agent

**从研究问题到可追溯的文献综述。**

一个在本机管理研究资料的文献工作台：拆解主题、检索论文、审查相关性，并基于原文生成可继续编辑的综述。

[![Python](https://img.shields.io/badge/Python-3.11%2B-3776AB?logo=python&logoColor=white)](pyproject.toml)
[![Node.js](https://img.shields.io/badge/Node.js-22.12%2B-5F7F68?logo=nodedotjs&logoColor=white)](frontend/package.json)
[![License: MIT](https://img.shields.io/badge/License-MIT-7C91B0)](LICENSE)

**简体中文** · [English](README.en.md)

[快速开始](#快速开始) · [使用手册](document/README.md) · [架构](document/ARCHITECTURE.md) · [参与贡献](CONTRIBUTING.md)

</div>

---

## 为研究过程保留依据

文献研究需要的不只是一个答案，还需要知道用了哪些查询、为什么保留某篇论文，以及正文结论来自哪里。Paper Research Agent 将这些步骤放进同一个工作区，保留检索记录、筛选证据、原文位置和写作版本。

| 能力 | 你可以做什么 |
| --- | --- |
| **从问题开始** | 输入自然语言主题，查看概念组、同义表达、备选分支与查询词；也支持直接输入关键词。 |
| **看清检索范围** | 分别查询 arXiv 与 OpenAlex，合并重复记录，查看来源错误、限流、截断和各轮新增论文。 |
| **追踪一个 benchmark** | 从论文、项目页或 arXiv 编号出发，找出报告了该基准结果的后续工作，并对照原文数字。例如 `paper-research-client benchmark start https://univtac.github.io/ --year-from 2026`。 |
| **审查筛选理由** | 将直接相关、补充阅读、待复核和排除条目分开展示，保留标题与摘要证据。 |
| **优先读取原文** | 优先访问 arXiv HTML 全文；其次复用已有 PDF，再降级到明确标注的原始摘要。 |
| **生成详细综述** | 按研究问题组织多章正文、比较表、导论和综合讨论，维护固定引用编号并检查引用覆盖。 |
| **继续未完成的工作** | 保存章节检查点；支持停止、恢复、版本切换和 Markdown 导出。另提供短篇 Related Work 模式。 |

后端为 **FastAPI / Python**，研究编排包含 **LangGraph**；前端为 **React / TypeScript / Vite**。模型可选择已登录的 **Codex CLI** 或 **OpenAI 兼容 API**。

```mermaid
flowchart LR
    Q[研究问题] --> P[概念与查询计划]
    P --> S[多源检索与去重]
    S --> F[证据筛选]
    F --> E[HTML / PDF / 摘要]
    E --> W[分章写作与审校]
    W --> M[版本化 Markdown]
```

## 快速开始

需要 **Python 3.11+**、**Node.js 22.12+**（CI 使用 Node.js 24），以及一种可用的模型后端。以下为源码运行方式。

### 1. 安装

```bash
git clone https://github.com/zk-yue/paper-research-agent.git
cd paper-research-agent
python3 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install -e '.[dev]'
```

Windows PowerShell 激活环境使用 `.venv\Scripts\Activate.ps1`。首次运行将 `.env.example` 复制为 `.env`；已有 `.env` 时保留原配置。

### 2. 选择模型后端

**使用已有 Codex CLI 登录**：CLI 需要单独安装，参见 [OpenAI 官方安装说明](https://learn.chatgpt.com/docs/codex/cli)。先在运行后端的同一系统用户下确认登录状态。

```bash
codex login status
# 尚未登录时：codex login
```

在 `.env` 中设置：

```dotenv
LLM_PROVIDER=codex
CODEX_CLI_PATH=codex
CODEX_MODEL=
CODEX_REASONING_EFFORT=medium
CODEX_TIMEOUT=300
```

`CODEX_MODEL` 留空使用 CLI 内置默认值；也可填写账户可用的模型。推理强度需要该模型支持。本项目使用独立临时会话，忽略个人 CLI 配置中的模型、MCP 与插件设置；无需把认证文件复制进仓库。详见[模型配置](document/README.md#模型配置)。

**使用 OpenAI 兼容 API**：将 `.env` 改为以下配置，并替换密钥、地址和模型名称。

```dotenv
LLM_PROVIDER=openai
OPENAI_API_KEY=your-api-key
OPENAI_BASE_URL=https://api.openai.com/v1
OPENAI_MODEL=your-model
```

### 3. 启动

```bash
# 终端 1：仓库根目录，激活虚拟环境后
python -m backend
```

```bash
# 终端 2
cd frontend
npm ci
npm run dev
```

打开 [localhost:5173](http://localhost:5173)。后端接口文档位于 [127.0.0.1:8000/docs](http://127.0.0.1:8000/docs)。

首次使用可输入一个研究问题，查看检索计划与筛选结果，再进入任务的“文献综述”生成文稿。详细综述无需先手动下载 PDF 或提取卡片。

<details>
<summary><strong>仅使用 CLI，或由后端提供构建后的前端</strong></summary>

```bash
paper-research --keywords "robot manipulation" "tactile sensing" --year-from 2024
```

```bash
cd frontend
npm run build
cd ..
python -m backend
```

构建后访问 [127.0.0.1:8000](http://127.0.0.1:8000)。前端开发服务器不再是必需的；后端仍需保持运行。源码兼容入口 `python backend/server.py` 和 `uvicorn backend.server:app` 继续可用。

</details>

### 在 Codex 对话里使用

在 Codex 中打开本仓库，调用 `$paper-research` 即可使用项目 Skill。例如，先说“找近三年关于机器人触觉的代表论文，列出入选理由”，再说“用刚才第 1、3、5 篇写一份中文综述”。对话和网页共用任务 ID。也可以在虚拟环境里直接调用同一客户端（后端需已启动）。

```bash
paper-research-client submit "机器人触觉如何用于抓取控制？" --year-from 2024
paper-research-client status TASK_ID
paper-research-client papers TASK_ID
paper-research-client review TASK_ID --papers 1 3 5 --language zh
paper-research-client export TASK_ID REVIEW_ID -o review.md
```

将示例中的 ID 换成提交命令返回的值。可用 `list` 找回任务，用 `status` 查看检索和各版综述的进度。综述状态为 `done` 后即可导出完整正文。

### 按会议和年份研究论文集

在“新建任务”选择“会议研究”，输入会议和举办年份。支持 CoRL、RSS、ICRA、IROS、CVPR、ICCV、NeurIPS、ICML、ICLR。工作台展示目录来源、收录篇数、摘要覆盖和本届热点。每项热点可以查看对应的会内论文和补充检索的会外工作。

```bash
paper-research-client conference start CoRL 2026 --focus WAM --focus VLA
paper-research-client status TASK_ID
paper-research-client conference export TASK_ID -o trends.md
paper-research-client ideas list TASK_ID
paper-research-client ideas export TASK_ID IDEA_ID -o focus.md
```

这条命令分别调研世界动作模型（WAM）与视觉语言动作模型（VLA）。每个专题独立记录代表论文、外部证据和机器人研究候选。也可先省略 `--focus`，读完趋势后在网页中追加，或运行 `paper-research-client ideas start --task-id TASK_ID --focus "选题"`。

热点图按每篇论文的主主题计数，占比以本届已收录的全部论文为分母。专题按自己的选题匹配论文，同一篇可以出现在多个专题中。会外对照用于核实已有研究和候选差异。

### 追踪 benchmark 的后续结果

在“新建任务”选择“基准追踪”，输入论文链接、项目页或 arXiv 编号。工作台识别基准名称和原文结果表，检索同名论文与施引论文，再核对可用原文里的数字。

```bash
paper-research-client benchmark start https://univtac.github.io/ --year-from 2026
paper-research-client status TASK_ID
paper-research-client benchmark export TASK_ID -o benchmark.md
```

只有名称和结果数字出现在同一段原文中的论文会计入“报告了结果”。引用一篇论文不等于在它的基准上做了实验。高低比较使用原文该任务的最高数字，并把仿真和实机分开；对不上任务或场景时，结果只记录数字。施引检索有上限，页面会写明取回数量和未读全文的篇数。

### 构思机器人研究 Idea

在新建任务页输入研究方向，或在已有任务的研究构思页选定核心论文。在 Codex 里也可以说“用刚才的论文构思机器人触觉研究 Idea，先查清已有工作”。工作台会展示研究地图、候选及其查重证据。选中一个候选后，可以追加一轮补检，或生成最小证伪实验、完整实验计划和投稿定位。

```bash
paper-research-client ideas start --topic "遮挡抓取中触觉反馈何时有用？"
paper-research-client ideas start --task-id TASK_ID --papers 1 3 --focus "找出现有基线的失效条件"
paper-research-client ideas status TASK_ID IDEA_ID
paper-research-client ideas deepen TASK_ID IDEA_ID CANDIDATE_ID
paper-research-client ideas export TASK_ID IDEA_ID -o idea.md
```

前两行是两种可选入口。对新主题做较充分的调研时，可给第一条命令加上 `--rounds 5`，用 `--year-from` 纳入更早的工作。网页中选择“主题深度检索”或“检索并构思”，设置起始年份、检索轮数并关闭快速模式，即可使用相同流程。

生成假设前，工作台按研究问题、方法与实验条件分批归纳有原文支持的记录，保留失败案例和相互矛盾的观察。展开候选的“构思依据”可看到启发它的论文和引文。每轮查重对去重后的候选论文分批初筛，每批最多 40 篇。系统随后核对最相近的论文，并向前和向后各追踪一层引文。网页的“调研依据”显示各批进度和来源缺口。

输入 `ideas list TASK_ID` 找回版本，用 `ideas status TASK_ID IDEA_ID --full` 查看完整证据和查询记录。每个候选默认最多两轮查重，每轮最多四条查询。用 `ideas extend` 可给指定候选追加一轮。会议定位结合会议官方范围、主会论文与当前研究证据。

## 本地数据与隐私

**本地保存不等于离线运行。** 检索词会发送到学术检索服务；主题、摘要、原文选段、写作指令和使用的参考模板会发送到所选模型服务。服务方的数据处理政策、使用额度与费用由你配置的后端决定。

- `.env`、认证文件、下载的论文、任务历史、提示词日志、个人预设和生成文稿均不应进入公开仓库。
- Codex 凭据由 CLI 自行管理；项目不要求在仓库中保存登录文件，也不修改个人 CLI 配置。
- 模型调用日志可能包含完整研究指令和原文选段。分享问题报告时，只提供经过脱敏的最小复现。
- 可以设置 `PAPER_RESEARCH_DATA_DIR` 将运行数据存到仓库之外；现有文件不会自动搬迁。

源码运行默认在项目目录保存数据，安装包运行默认使用用户数据目录。路径与备份方式见[数据管理](document/README.md#数据管理)。发布前的文件、历史和源码包检查见 [CONTRIBUTING.md](CONTRIBUTING.md)。`.gitignore` 无法移除已经进入 Git 历史的文件。

## 结果如何校验

每版详细综述固定输入快照与全局引用编号，检查论文的章节归属、正文引用以及同一论文、同一段落中的原文摘录。正文覆盖率不把参考文献列表中的条目算进去。章节和导论、讨论还会经过模型语义审校，结果与质量提示一并保存。

详细综述的逐篇证据表列出任务、数据或硬件、实验条件、基线、指标、结果与局限。对于缺项或疑似冲突，系统会在可用全文中定位相关段落、HTML 表格或 PDF 页。读者可以从导出的 Markdown 核对原文位置，以及两篇论文究竟在同样条件下得出了相反结论，还是采用了不同的实验设置。

这些检查提供**可追溯性**，不构成正确性的证明。检索受索引、年份、预算和服务可用性影响；摘要证据不能支持全文独有细节；模型可能误读文献。当前实现面向**本机单用户、单后端进程**，不提供账户认证，也不承诺穷尽检索或自动完成可发表的系统综述。

评估协议：[检索与筛选](document/SEARCH_EVALUATION.md) · [综述与证据](document/SURVEY_EVALUATION.md)。公开仓库不附带个人研究任务和运行日志。

## 开发

```bash
python -m ruff check .
python -m ruff format --check .
python -m pytest

cd frontend
npm run lint
npm test
npm run build
```

默认测试使用临时数据和模拟 HTTP / 模型响应，不依赖登录或真实模型额度。真实联网评估需要单独运行。Python 依赖以 `pyproject.toml` 为准，前端使用 `package-lock.json` 固定依赖解析。

也可以使用 `make check` 执行本地检查。准备分发源码时运行：

```bash
make release-check
```

它检查发布文件、构建 sdist / wheel，并扫描归档内容，不执行上传。sdist 包含前后端源码与文档；wheel 仅提供 Python API / CLI，不包含构建后的 Web UI。不要直接压缩包含本地研究资料的工作目录。

| 文档 | 内容 |
| --- | --- |
| [使用手册](document/README.md) | 检索模式、综述版本、配置、数据与常见问题 |
| [架构说明](document/ARCHITECTURE.md) | 服务边界、后台作业、存储与证据流水线 |
| [前端开发](frontend/README.md) | 开发代理、组件职责、状态与接口 |
| [贡献指南](CONTRIBUTING.md) | 本地检查、变更约定与发布前检查 |
| [安全政策](SECURITY.md) | 漏洞报告与部署边界 |

欢迎提交可复现的问题、文档改进与聚焦的 PR。涉及检索或综述质量时，请区分“来源未检索到”“筛选决定”“证据不足”和“写作错误”，以便定位具体阶段。

## 许可证

项目代码采用 [MIT](LICENSE) 许可证。依赖保留各自许可证；论文、导入的范文和用户资料不因本项目采用 MIT 而改变其权利归属。本项目不随源码分发个人论文库或认证数据。
