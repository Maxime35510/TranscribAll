"""Build the public source snapshot and the release ZIP from the committed code.

    .venv\\Scripts\\python.exe tools\\build_release.py

Only the paths listed in PUBLIC are published, so a new file in the repository stays private until it
is added there. Writes to release/, which Git ignores. Needs Git and Node.js. Publishes nothing.
"""
import hashlib
import io
import json
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PUBLIC = [
    "backend", "frontend", "tools", "docs/ARCHITECTURE.md", "docs/RECOVERY.md",
    "setup.bat", "start.bat", "update.bat", "README.md", "CHANGELOG.md", "THIRD_PARTY_NOTICES.md",
    "LICENSE", "CONTRIBUTING.md", "SECURITY.md", "docs/images",
    ".gitignore", ".gitattributes",
]


def git(*args: str) -> bytes:
    return subprocess.run(["git", *args], cwd=ROOT, check=True,
                          capture_output=True).stdout


def main() -> int:
    paths = PUBLIC
    if missing := [p for p in paths if not (ROOT / p).exists()]:
        raise SystemExit(f"Missing release files: {missing}")
    if changed := git("status", "--porcelain", "--", *paths).decode().strip():
        print(f"Commit these first, so the release matches the history:\n{changed}")
        return 1
    release, snapshot = ROOT / "release", ROOT / "release" / "public"
    if (snapshot / ".git").exists():
        print(f"{snapshot} is a Git repository. Move it elsewhere before building again.")
        return 1

    frontend = ROOT / "frontend"
    shutil.rmtree(frontend / "dist", ignore_errors=True)
    subprocess.run([shutil.which("npm") or "npm", "run", "build"], cwd=frontend, check=True)

    version = json.loads((frontend / "package.json").read_text(encoding="utf-8"))["version"]
    name = f"TranscribAll-{version}"
    source = zipfile.ZipFile(io.BytesIO(git("-c", "core.autocrlf=false", "archive", "--format=zip", "HEAD", "--", *paths)))
    shutil.rmtree(snapshot, ignore_errors=True)
    source.extractall(snapshot)

    stamp = source.infolist()[0].date_time  # the commit time, so a rebuild gives the same entries
    files = {i.filename: source.read(i) for i in source.infolist() if not i.is_dir()}
    for path in (frontend / "dist").rglob("*"):
        if path.is_file():
            files[path.relative_to(ROOT).as_posix()] = path.read_bytes()
    target = release / f"{name}.zip"
    with zipfile.ZipFile(target, "w") as archive:
        for relative in sorted(files):
            info = zipfile.ZipInfo(f"{name}/{relative}", stamp)
            info.compress_type = zipfile.ZIP_DEFLATED
            archive.writestr(info, files[relative])
    digest = hashlib.sha256(target.read_bytes()).hexdigest()
    (release / f"{target.name}.sha256").write_text(f"{digest}  {target.name}\n", encoding="ascii", newline="\n")
    print(f"Commit   {git('rev-parse', 'HEAD').decode().strip()}\nSnapshot {snapshot}\n"
          f"Release  {target} ({len(files)} files)\nSHA-256  {digest}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
