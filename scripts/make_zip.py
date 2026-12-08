"""Zip the project for submission, excluding build artefacts and local state.

Run LAST, after the final commit:  python scripts/make_zip.py
Lists the top level of the zip and checks the key deliverables are inside.
"""

import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT.parent / "Fahim_Fahad_Intus_AE_Task.zip"
SKIP_DIRS = {".git", ".venv", "target", "logs", "dbt_packages", "__pycache__", "_review_copy"}
SKIP_SUFFIXES = {".duckdb", ".wal", ".pyc"}
SKIP_FILES = {".user.yml"}  # dbt local user id (gitignored)
REQUIRED = ["SUMMARY.md", "README.md", "dashboard/dashboard.png", "dashboard/dashboard.pdf",
            "dashboard/index.html", "requirements.txt", "dbt_project.yml"]


def main() -> int:
    names = []
    with zipfile.ZipFile(OUT, "w", zipfile.ZIP_DEFLATED) as zf:
        for path in sorted(ROOT.rglob("*")):
            rel = path.relative_to(ROOT)
            if path.is_dir() or any(part in SKIP_DIRS for part in rel.parts):
                continue
            if path.suffix in SKIP_SUFFIXES or path.name in SKIP_FILES or path.name.endswith(".duckdb.wal"):
                continue
            arcname = (Path(ROOT.name) / rel).as_posix()
            zf.write(path, arcname)
            names.append(rel.as_posix())

    print(f"wrote {OUT} ({OUT.stat().st_size // 1024} KB, {len(names)} files)")
    top = sorted({n.split("/")[0] + ("/" if "/" in n else "") for n in names})
    print("top level of", ROOT.name + "/:", "  ".join(top))
    missing = [r for r in REQUIRED if r not in names]
    leaked = [n for n in names if any(part in SKIP_DIRS for part in n.split("/"))]
    for r in REQUIRED:
        print(f"  {'OK     ' if r in names else 'MISSING'} {r}")
    if missing or leaked:
        print("ERROR: missing", missing, "leaked", leaked)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
