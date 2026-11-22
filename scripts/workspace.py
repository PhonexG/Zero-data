"""Workspace commands; keep builds in .cache and clean only known generated files."""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def run(command: list[str], *, frontend: bool = False) -> None:
    env = {
        **os.environ,
        "PYTHONDONTWRITEBYTECODE": "1",
        "PYTHONPATH": str(ROOT / "src"),
        "POLARS_MAX_THREADS": "1",
        "OPENBLAS_NUM_THREADS": "1",
    }
    subprocess.run(
        command, cwd=ROOT / "apps/zero_data" if frontend else ROOT, env=env, check=True
    )


def build_directory() -> Path:
    """Forward Flutter's required build path without changing global Flutter settings."""
    destination, link = ROOT / ".cache" / "flutter-build", ROOT / "apps/zero_data" / "build"
    destination.parent.mkdir(exist_ok=True)
    if link.is_symlink():
        if link.resolve() != destination:
            raise ValueError(
                "apps/zero_data/build points elsewhere; leave this user configuration alone"
            )
    elif link.exists():
        if destination.exists():
            raise ValueError(
                "Both build directories exist; inspect them before moving anything"
            )
        link.rename(destination)
        # Flutter stores lexical output paths in stamps and CMake stores absolute paths.
        # After redirecting build/, stale metadata can delete newly written aliased files.
        for generated in [
            ROOT / "apps/zero_data/.dart_tool/flutter_build",
            destination / "linux",
        ]:
            if generated.is_dir() and not generated.is_symlink():
                shutil.rmtree(generated)
    else:
        destination.mkdir(exist_ok=True)
    if not link.is_symlink():
        link.symlink_to(Path("../../.cache/flutter-build"), target_is_directory=True)
    return destination


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["check", "web", "linux", "clean"])
    args = parser.parse_args()
    if args.action == "check":
        build_directory()
        run(["ruff", "check", "src", "tests", "scripts"])
        run(["ruff", "format", "--check", "src", "tests", "scripts"])
        run(["pytest", "-q"])
        run(
            ["dart", "format", "--output=none", "--set-exit-if-changed", "lib", "test"],
            frontend=True,
        )
        run(["flutter", "analyze"], frontend=True)
        run(["flutter", "test"], frontend=True)
    elif args.action in {"web", "linux"}:
        destination = build_directory()
        command = ["flutter", "build", args.action, "--release"]
        if args.action == "web":
            command.extend(["--no-web-resources-cdn", "--output", str(destination / "web")])
        run(command, frontend=True)
    else:
        # Exact generated paths only. Never follow symlinks or touch datasets/credentials.
        for relative in [
            "apps/zero_data/build",
            ".cache/flutter-build",
            "apps/zero_data/.dart_tool",
            "apps/zero_data/linux/flutter/ephemeral",
            ".cache/ruff",
            ".pytest_cache",
            ".ruff_cache",
        ]:
            path = ROOT / relative
            if path.is_symlink():
                if (
                    relative == "apps/zero_data/build"
                    and path.resolve() == ROOT / ".cache/flutter-build"
                ):
                    path.unlink()
            elif path.is_dir():
                shutil.rmtree(path)
        for name in ["src", "tests", "scripts"]:
            directory = ROOT / name
            if directory.is_dir() and not directory.is_symlink():
                for path in directory.rglob("__pycache__"):
                    if path.is_dir() and not path.is_symlink():
                        shutil.rmtree(path)
        (ROOT / "apps/zero_data" / ".flutter-plugins-dependencies").unlink(missing_ok=True)
        print(
            "Removed generated caches/builds; datasets, credentials and source code untouched."
        )


if __name__ == "__main__":
    main()
