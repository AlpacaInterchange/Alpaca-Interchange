"""Build a release archive from this working tree.

    .venv\\Scripts\\python.exe build_release.py

Writes `AlpacaInterchange_v<version>/` and a matching `.zip` into the archive
folder, taking the version from app/branding.py so the name can never drift
from what the launcher prints.

What ships is decided by an allowlist, not by copying the folder and deleting
things afterwards. A release that accidentally carries someone's chat database
or their private cards cannot be un-published, so the safe failure here is
leaving a file out rather than putting one in.
"""

import os
import re
import shutil
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent
# Inside the project, so a build leaves nothing elsewhere on the drive. Ignored
# by git; set ALPACA_RELEASE_DIR to build somewhere else.
ARCHIVE = Path(os.environ.get("ALPACA_RELEASE_DIR") or ROOT / "release")

# Files and folders that make up a release, named individually.
FILES = (
    ".gitignore",
    "Alpaca Interchange.bat",
    "AlpacaInterchange.png",
    "LICENSE",
    "README.md",
    "build_release.py",
    "config.json",
    "install.bat",
    "requirements.txt",
)

TREES = ("app", "web")

# Folders the user fills. They ship empty, so the application has somewhere to
# put things on first launch and the layout explains itself.
EMPTY = ("Lore", "Scripts", "Persona Card")

# The one piece of content that ships: the bundled help character.
BUNDLED = (
    "Character Card/Alpaca_Interchange_Help.json",
    "Character Card/Alpaca_Interchange_Help.png",
)

# Never copied out of app/ or web/, whatever else is in there.
SKIP_DIRS = {"__pycache__", ".pytest_cache"}
SKIP_SUFFIXES = {".pyc", ".pyo", ".pyd"}


def version() -> str:
    """Read VERSION out of branding.py without importing Pillow."""
    text = (ROOT / "app" / "branding.py").read_text(encoding="utf-8")
    found = re.search(r'^VERSION\s*=\s*"([^"]+)"', text, re.MULTILINE)
    if not found:
        raise SystemExit("No VERSION found in app/branding.py")
    return found.group(1)


def copy_tree(source: Path, target: Path) -> int:
    copied = 0
    for path in sorted(source.rglob("*")):
        if any(part in SKIP_DIRS for part in path.parts):
            continue
        if path.suffix.lower() in SKIP_SUFFIXES:
            continue
        destination = target / path.relative_to(source)
        if path.is_dir():
            destination.mkdir(parents=True, exist_ok=True)
        else:
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(path, destination)
            copied += 1
    return copied


def build() -> Path:
    name = f"AlpacaInterchange_v{version().replace('.', '_')}"
    staging = ARCHIVE / name / name
    if staging.parent.exists():
        shutil.rmtree(staging.parent)
    staging.mkdir(parents=True)

    missing, count = [], 0
    for relative in FILES:
        source = ROOT / relative
        if not source.is_file():
            missing.append(relative)
            continue
        shutil.copy2(source, staging / relative)
        count += 1

    for tree in TREES:
        source = ROOT / tree
        if not source.is_dir():
            missing.append(f"{tree}/")
            continue
        count += copy_tree(source, staging / tree)

    for relative in BUNDLED:
        source = ROOT / relative
        if not source.is_file():
            missing.append(relative)
            continue
        (staging / relative).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, staging / relative)
        count += 1

    # An empty directory does not survive a zip, and git will not track one
    # either, so each gets a .gitkeep to hold its place.
    for folder in EMPTY:
        target = staging / folder
        target.mkdir(parents=True, exist_ok=True)
        (target / ".gitkeep").write_text("", encoding="utf-8")

    if missing:
        print("  Missing, not packaged:")
        for relative in missing:
            print(f"    {relative}")

    archive = ARCHIVE / f"{name}.zip"
    if archive.exists():
        archive.unlink()
    with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as bundle:
        for path in sorted(staging.rglob("*")):
            bundle.write(path, path.relative_to(staging.parent))

    print(f"  {count} files packaged")
    print(f"  folder: {staging.parent}")
    print(f"  zip:    {archive}  ({archive.stat().st_size / 1024:.0f} KB)")
    return archive


def verify(archive: Path) -> None:
    """Refuse to call a release good without looking inside it.

    The check that matters is the negative one: no database, no virtual
    environment, no personal cards. Everything else is recoverable by building
    again; publishing someone's chat history is not.
    """
    banned = ("data/", ".venv/", "avatars/", "cards/", "_previous/", "_removed/",
              "__pycache__", ".db", ".lnk")
    with zipfile.ZipFile(archive) as bundle:
        names = bundle.namelist()
        bad = [n for n in names
               if any(token in n for token in banned)]
        if bad:
            raise SystemExit(f"  REFUSED - release contains: {bad[:6]}")

        required = ("app/main.py", "app/lore.py", "app/scripts.py",
                    "app/jsbox.py", "app/jsworker.py", "app/inject.py",
                    "web/js/lore.js", "web/js/scriptlib.js",
                    "install.bat", "requirements.txt")
        stem = names[0].split("/")[0]
        absent = [r for r in required if f"{stem}/{r}" not in names]
        if absent:
            raise SystemExit(f"  REFUSED - release is missing: {absent}")

    print(f"  verified: {len(names)} entries, nothing personal, nothing missing")


if __name__ == "__main__":
    ARCHIVE.mkdir(parents=True, exist_ok=True)
    print(f"Building Alpaca Interchange v{version()}")
    verify(build())
    print("  done")
