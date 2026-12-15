# Contributing

The complete skill lives in [.agents/skills/paper-research](.agents/skills/paper-research). Keep research judgments in the calling session and deterministic data operations in `scripts/session/`. Both the repository command `python -m backend.session` and the portable `scripts/research.py` launcher use that code.

## Development

Use Python 3.11 or newer. From the repository root run the following commands.

```bash
python -m venv .venv
source .venv/bin/activate
python -m pip install -e '.[dev]'
make check
```

On Windows, activate the environment with `.venv\Scripts\Activate.ps1`. The checks also run directly with `python -m ruff check .`, `python -m ruff format --check .` and `python -m pytest`.

- Declare runtime dependencies in the skill's `requirements.txt`. The root installer and Python package read this file.
- Use synthetic papers, temporary directories and mocked index responses in tests. Keep tests offline. Cover existing session records when changing the file format.
- Keep stable paper and passage IDs, preserve retrieval diagnostics and attribute quotes to original sources. Use atomic writes for session data.
- Update [the tool reference](.agents/skills/paper-research/references/tool.md) when commands or record formats change.

## Packaging

`make build` creates a portable ZIP from the allowlist in [scripts/package_skill.py](scripts/package_skill.py). Set `SKILL_ZIP` to an unused path when building another archive. Check that a copied skill works in an unrelated project. Update the allowlist and `MANIFEST.in` when changing the files needed at runtime.

`make release-check` also scans the worktree and reachable Git history. CI builds and inspects the Python distributions and tests the installed helpers outside the checkout.

Keep local configuration, credentials, downloaded papers and run directories private. Use a sanitized example when reporting a problem. Follow [SECURITY.md](SECURITY.md) for security reports.
