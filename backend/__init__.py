"""Expose the bundled skill as python -m backend.session in a source checkout."""

from pathlib import Path

_skill_scripts = Path(__file__).resolve().parents[1] / ".agents/skills/paper-research/scripts"
if _skill_scripts.is_dir():
    __path__.append(str(_skill_scripts))
