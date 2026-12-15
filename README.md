# Paper Research

[English](README.en.md) · [Skill 说明](.agents/skills/paper-research/SKILL.md) · [工具与数据格式](.agents/skills/paper-research/references/tool.md) · [评审方法](.agents/skills/paper-research/references/review.md)

`$paper-research` 是一个用于文献检索、综述、基准核对和选题查重的 Skill。当前会话负责制定检索策略、解读原文、评审和写作。随附的 Python 脚本负责查询 arXiv 与 OpenAlex、合并文献、追踪引文、定位原文和核验摘录。

## 在当前仓库使用

使用 Python 3.11 或更新版本，在仓库根目录安装依赖。

```bash
python -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python -m backend.session --help
```

在支持项目 Skill 的会话中输入调研问题。

> $paper-research 调研机器人如何在柔性线缆操作中维持接触。比较视觉和触觉路线，核对最近工作的原文，列出反例与可证伪的研究方向。

## 在其他项目使用

将 [.agents/skills/paper-research](.agents/skills/paper-research) 整个目录复制到目标项目的 `.agents/skills/` 下。也可以运行以下命令生成便携包，再解压到目标项目的 `.agents/skills/` 下。

```bash
python scripts/package_skill.py dist/paper-research.zip
```

打包命令只创建新文件，重复打包时可指定其他路径。在目标项目根目录安装随包提供的依赖并验证入口。

```bash
python -m pip install -r .agents/skills/paper-research/requirements.txt
python .agents/skills/paper-research/scripts/research.py --help
```

## 调研记录

每个问题使用独立的运行目录。已有记录先查 `status`，新问题用 `init` 创建目录。下例展示一次检索。

```bash
python -m backend.session outputs/demo init "机器人操作中的接触保持" --branches task alternatives counter
python -m backend.session outputs/demo search '"cable routing" robot' --branch task --exact
python -m backend.session outputs/demo list --round Q01
python -m backend.session outputs/demo status
```

- `session.json` 记录查询、来源诊断、去重后的论文编号和引文关系。`import` 可从文献数组或旧版 `task.json` 提取原始文献。
- `read` 返回可引用的原文段落。`--full` 尝试读取 arXiv HTML，`--pdf` 读取指定的本地 PDF。快照存放在 `sources/`。
- 完整调研由当前会话撰写 `review.json` 和 `report.md`。`check --export` 校验来源、摘录与引用关系，导出 `evidence.md`。结论是否得到原文支持由当前会话核对。

检索词和引文标识会发送到相应的学术索引。OpenAlex 可选密钥 `OPENALEX_API_KEY` 从进程环境读取。个人文献和调研结果保存在本地，分发时只需提供 Skill 包。

[开发与验证](CONTRIBUTING.md) · [数据安全](SECURITY.md) · [MIT 许可](LICENSE)
