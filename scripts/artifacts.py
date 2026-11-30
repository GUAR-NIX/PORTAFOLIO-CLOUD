"""Download the large files that are not stored in Git (standard library only).

Trained models, Power BI files and processed datasets are published as assets of a GitHub Release.
`artifacts.json` lists each file with its size and SHA-256, so a download is only accepted if it is
byte-for-byte the file the results in the READMEs were produced with.

Usage, from the repository root:

    python scripts/artifacts.py fetch                       # every artifact
    python scripts/artifacts.py fetch --project <folder>    # only one project
    python scripts/artifacts.py verify                      # check the local copies, download nothing
    python scripts/artifacts.py list                        # what is published and where

Maintainers, after retraining:  python scripts/artifacts.py manifest <path> [<path> ...]
then upload each file to the release under the asset name printed by `list`.

Spanish: descarga los archivos grandes (modelos y datos procesados) publicados en un GitHub Release y
comprueba su SHA-256. Ejemplo: `python scripts/artifacts.py fetch --project <carpeta>`.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MANIFEST = ROOT / "artifacts.json"
CHUNK = 1 << 20


def asset_name(path: str) -> str:
    """Release assets are flat, so the folder separators become double underscores."""
    return path.replace("/", "__")


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(CHUNK), b""):
            digest.update(block)
    return digest.hexdigest()


def load() -> dict:
    return json.loads(MANIFEST.read_text(encoding="utf-8"))


def base_url(manifest: dict) -> str:
    override = os.environ.get("ARTIFACTS_BASE_URL")
    if override:
        return override.rstrip("/")
    return f"https://github.com/{manifest['repository']}/releases/download/{manifest['release']}"


def select(manifest: dict, project: str | None) -> list[dict]:
    files = manifest["files"]
    if project:
        prefix = project.strip("/") + "/"
        files = [f for f in files if f["path"].startswith(prefix)]
        if not files:
            print(f"No artifacts listed for project '{project}': nothing to do")
    return files


def download(url: str, dest: Path, expected: str, attempts: int = 3) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    for attempt in range(1, attempts + 1):
        fd, tmp_name = tempfile.mkstemp(dir=dest.parent, prefix=".download-")
        tmp = Path(tmp_name)
        try:
            digest = hashlib.sha256()
            request = urllib.request.Request(url, headers={"User-Agent": "artifacts-fetch"})
            with os.fdopen(fd, "wb") as out, urllib.request.urlopen(request, timeout=60) as response:
                for block in iter(lambda: response.read(CHUNK), b""):
                    digest.update(block)
                    out.write(block)
            if digest.hexdigest() != expected:
                raise ValueError(f"SHA-256 mismatch for {url}")
            os.replace(tmp, dest)
            return
        except Exception as error:  # retried, then reported
            tmp.unlink(missing_ok=True)
            if attempt == attempts:
                raise SystemExit(f"Could not download {url}: {error}") from error
            time.sleep(2 * attempt)


def cmd_fetch(args: argparse.Namespace) -> int:
    manifest = load()
    base = base_url(manifest)
    for entry in select(manifest, args.project):
        dest = ROOT / entry["path"]
        if dest.exists() and sha256(dest) == entry["sha256"]:
            print(f"ok          {entry['path']}")
            continue
        print(f"downloading {entry['path']} ({entry['size'] / 1e6:.1f} MB)")
        download(f"{base}/{asset_name(entry['path'])}", dest, entry["sha256"])
    return 0


def cmd_verify(args: argparse.Namespace) -> int:
    problems = 0
    for entry in select(load(), args.project):
        dest = ROOT / entry["path"]
        if not dest.exists():
            status = "missing"
        elif sha256(dest) != entry["sha256"]:
            status = "changed"
        else:
            status = "ok"
        problems += status != "ok"
        print(f"{status:<8} {entry['path']}")
    return 1 if problems else 0


def cmd_list(args: argparse.Namespace) -> int:
    manifest = load()
    base = base_url(manifest)
    for entry in select(manifest, args.project):
        print(f"{entry['size'] / 1e6:7.1f} MB  {entry['path']}\n            {base}/{asset_name(entry['path'])}")
    return 0


def cmd_manifest(args: argparse.Namespace) -> int:
    manifest = load() if MANIFEST.exists() else {"repository": args.repository, "release": args.release, "files": []}
    if args.repository:
        manifest["repository"] = args.repository
    if args.release:
        manifest["release"] = args.release
    entries = {f["path"]: f for f in manifest["files"]}
    for raw in args.paths:
        path = Path(raw).resolve()
        rel = path.relative_to(ROOT).as_posix()
        entries[rel] = {"path": rel, "size": path.stat().st_size, "sha256": sha256(path)}
    manifest["files"] = sorted(entries.values(), key=lambda f: f["path"])
    MANIFEST.write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"{len(manifest['files'])} artifacts in {MANIFEST.name}")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = parser.add_subparsers(dest="command", required=True)
    for name, func in (("fetch", cmd_fetch), ("verify", cmd_verify), ("list", cmd_list)):
        p = sub.add_parser(name)
        p.add_argument("--project", help="project folder, e.g. eurosat-uso-de-suelo")
        p.set_defaults(func=func)
    p = sub.add_parser("manifest")
    p.add_argument("paths", nargs="+")
    p.add_argument("--repository", help="owner/name, only needed the first time")
    p.add_argument("--release", help="release tag, only needed the first time")
    p.set_defaults(func=cmd_manifest)
    args = parser.parse_args()
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
