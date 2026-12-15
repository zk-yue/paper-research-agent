# Paper Research

[简体中文](README.md) · [Skill](.agents/skills/paper-research/SKILL.md) · [Tool reference](.agents/skills/paper-research/references/tool.md) · [Review protocol](.agents/skills/paper-research/references/review.md)

`$paper-research` is a skill for literature searches, reviews, benchmark comparisons and research ideation. The current session plans searches, interprets sources, evaluates proposals and writes the report. The bundled Python tools query arXiv and OpenAlex, merge records, trace citations, locate passages and verify quotes.

## Use in this repository

Install the dependencies with Python 3.11 or newer from the repository root.

```bash
python -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python -m backend.session --help
```

Open the project in a client that supports skills and ask a research question.

> $paper-research Review how robots maintain contact during cable manipulation. Compare vision and touch, check primary sources and identify counterexamples and falsifiable hypotheses.

## Use in another project

Copy the entire [.agents/skills/paper-research](.agents/skills/paper-research) directory into the target project's `.agents/skills/`. Alternatively, create a portable archive and extract it there. Choose a new filename if the target already exists.

```bash
python scripts/package_skill.py dist/paper-research.zip
```

Run these commands from the target project.

```bash
python -m pip install -r .agents/skills/paper-research/requirements.txt
python .agents/skills/paper-research/scripts/research.py --help
```

## Research records

Use one directory per question. Start with `status` to resume a run or `init` to create one. For example, from the source checkout run the following commands.

```bash
python -m backend.session outputs/demo init "Robot contact maintenance" --branches task alternatives counter
python -m backend.session outputs/demo search '"cable routing" robot' --branch task --exact
python -m backend.session outputs/demo list --round Q01
python -m backend.session outputs/demo status
```

- `session.json` stores queries, diagnostics, stable paper IDs and citation links. `import` accepts raw papers or extracts bibliographic records from an older `task.json`.
- `read` returns addressable passages. Use `--full` for arXiv HTML or `--pdf` with a local PDF. Snapshots live in `sources/`.
- The current session writes `review.json` and `report.md` for a full review. `check --export` verifies quotes and references and writes `evidence.md`. The current session checks whether the evidence supports each claim.

Search terms and citation IDs go to the corresponding indexes. The optional `OPENALEX_API_KEY` comes from the process environment. Keep research data local when sharing the skill.

[Development](CONTRIBUTING.md) · [Security](SECURITY.md) · [MIT license](LICENSE)
