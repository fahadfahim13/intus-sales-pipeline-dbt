"""Zip the project for submission, excluding build artefacts and local state."""

import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT.parent / "Fahim_Fahad_Intus_AE_Task.zip"
SKIP_DIRS = {".venv", "target", "logs", "dbt_packages", "__pycache__"}
SKIP_SUFFIXES = {".duckdb", ".wal"}

with zipfile.ZipFile(OUT, "w", zipfile.ZIP_DEFLATED) as zf:
    for path in sorted(ROOT.rglob("*")):
        rel = path.relative_to(ROOT)
        if any(part in SKIP_DIRS for part in rel.parts) or path.suffix in SKIP_SUFFIXES or path.is_dir():
            continue
        zf.write(path, Path(ROOT.name) / rel)
print(f"wrote {OUT} ({OUT.stat().st_size // 1024} KB)")
