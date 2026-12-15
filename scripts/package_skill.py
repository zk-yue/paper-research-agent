"""Package the self-contained paper-research skill without workspace data."""

import argparse
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

ROOT = Path(__file__).resolve().parents[1]
SKILL = ROOT / ".agents" / "skills" / "paper-research"
FILES = (
    "SKILL.md",
    "requirements.txt",
    "references/tool.md",
    "references/review.md",
    "scripts/research.py",
    "scripts/session/__init__.py",
    "scripts/session/__main__.py",
    "scripts/session/audit.py",
    "scripts/session/corpus.py",
    "scripts/session/evidence.py",
    "scripts/session/metadata.py",
    "scripts/session/retrieval.py",
    "scripts/session/sources.py",
    "scripts/session/storage.py",
)


def package(target: Path):
    """Write only the reviewed skill files and license to a fresh archive."""
    files = {name: SKILL / name for name in FILES}
    files["LICENSE"] = ROOT / "LICENSE"
    for path in files.values():
        if not path.is_file() or path.resolve() != path:
            raise ValueError(f"Expected a regular file at {path}")

    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open("xb") as stream:
        try:
            with ZipFile(stream, "w", compression=ZIP_DEFLATED) as archive:
                for name, path in files.items():
                    archive.write(path, f"{SKILL.name}/{name}")
        except BaseException:
            stream.close()
            target.unlink(missing_ok=True)
            raise


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("target", nargs="?", type=Path, default=Path("outputs/paper-research.zip"))
    args = parser.parse_args()
    package(args.target)
    print(args.target)
