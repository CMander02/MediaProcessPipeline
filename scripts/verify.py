#!/usr/bin/env python3
"""Run the checks for the parts of the repo a change touches.

    uv run --no-sync scripts/verify.py --all       every suite, including Android
    python scripts/verify.py                      changes since HEAD
    python scripts/verify.py --staged             staged files in a clean copy
    python scripts/verify.py --staged --serial    small server, one suite at a time
    python scripts/verify.py --area web --area desktop

--staged is the one to use before committing when the working tree also holds other,
unrelated uncommitted changes: they are left out, so they can neither break nor hide
a failure. Exits 0 only when every selected check passed.
"""

from __future__ import annotations

import argparse
import os
import signal
import stat
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager, nullcontext
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WINDOWS = os.name == "nt"
BUDGET_SECONDS = 300

# Run each area's commands in order. The shell resolves npm/npx on Windows.
CHECKS: dict[str, list[tuple[str, str, str]]] = {
    "web": [
        ("version", "web", "npm run version:check"),
        ("lint", "web", "npm run lint"),
        ("unit tests", "web", "npm test{vitest_args}"),
        ("types & build", "web", "npm run build"),
    ],
    "backend": [
        (
            "pytest",
            ".",
            "{python} -m pytest tests -q -rs -p no:cacheprovider "
            "-n auto --maxprocesses={pytest_workers} --dist=loadfile --basetemp={temp}",
        ),
    ],
    "desktop": [
        ("node tests", "desktop", "npm test"),
    ],
    "android": [
        ("plugins", "web", "npx cap update android"),
        ("unit tests", "web", "node scripts/android-gradle.mjs app:testDebugUnitTest"),
    ],
}


def area_of(path: str) -> str | None:
    if path.startswith("web/android/"):
        return "android"
    if path.startswith("web/"):
        return None if path.startswith("web/dist/") else "web"
    if path.startswith(("backend/", "tests/")) or path in {"pyproject.toml", "uv.lock"}:
        return "backend"
    if path.startswith("desktop/"):
        return "desktop"
    return None


def git(*args: str, cwd: Path = ROOT) -> str:
    return subprocess.run(
        ["git", *args], cwd=cwd, check=True, capture_output=True, text=True, encoding="utf-8"
    ).stdout


def changed_paths(staged: bool) -> list[str]:
    if staged:
        return [p for p in git("diff", "--cached", "--name-only").splitlines() if p]
    tracked = git("diff", "HEAD", "--name-only").splitlines()
    untracked = git("ls-files", "--others", "--exclude-standard").splitlines()
    return [p for p in tracked + untracked if p]


def venv_python() -> str:
    candidate = ROOT / ".venv" / ("Scripts/python.exe" if WINDOWS else "bin/python")
    return str(candidate) if candidate.exists() else sys.executable


def link_dir(link: Path, target: Path) -> None:
    """Directory junction on Windows (no admin rights needed), symlink elsewhere."""
    if not target.exists() or link.exists():
        return
    if WINDOWS:
        import _winapi  # noqa: PLC0415 - Windows only

        _winapi.CreateJunction(str(target), str(link))
    else:
        link.symlink_to(target, target_is_directory=True)


def unlink_dir(link: Path) -> None:
    """Remove the link itself, never what it points to."""
    if link.is_symlink():
        link.unlink()
        return
    try:
        attributes = getattr(os.lstat(link), "st_file_attributes", 0)
    except OSError:
        return
    if attributes & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0):
        os.rmdir(link)  # a junction: rmdir drops the link and leaves the target alone


@contextmanager
def staged_copy(work: Path):
    # Export the index directly. This includes partial staging, additions and deletions.
    git("checkout-index", "--all", f"--prefix={work.as_posix()}/")
    links = [work / area / "node_modules" for area in ("web", "desktop")]
    try:
        for link in links:
            link_dir(link, ROOT / link.relative_to(work))
        yield work
    finally:
        for link in links:
            unlink_dir(link)


def run_command(
    command: str, cwd: Path, deadline: float, env: dict[str, str], verbose: bool
) -> str:
    if time.monotonic() >= deadline:
        return "TIMEOUT"
    with subprocess.Popen(
        command,
        cwd=cwd,
        shell=True,
        env=env,
        start_new_session=not WINDOWS,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        encoding="utf-8",
        errors="replace",
    ) as process:
        try:
            output, _ = process.communicate(timeout=max(0, deadline - time.monotonic()))
            status = "PASS" if process.returncode == 0 else "FAIL"
        except subprocess.TimeoutExpired:
            # Stop only this check and its children, including npm/pytest workers.
            if WINDOWS:
                subprocess.run(
                    ["taskkill", "/PID", str(process.pid), "/T", "/F"], capture_output=True
                )
            else:
                os.killpg(process.pid, signal.SIGKILL)
            output, _ = process.communicate()
            status = "TIMEOUT"
        if verbose or status != "PASS":
            print(output, flush=True)
        return status


def run_checks(
    areas: list[str], base: Path, temp: Path, deadline: float, verbose: bool, serial: bool,
):
    def run_area(area: str) -> list[tuple[str, str, float]]:
        env = dict(os.environ, PYTHONUTF8="1")
        if area == "android":
            # cap update writes plugin metadata here. Unit tests need no copy of web/dist.
            (base / "web/android/app/src/main/assets/public").mkdir(parents=True, exist_ok=True)
            env["GRADLE_OPTS"] = env.get("GRADLE_OPTS", "") + (
                f" -Dorg.gradle.daemon=false -Dorg.gradle.workers.max={1 if serial else 2}"
            )
        results = []
        for label, directory, command in CHECKS[area]:
            name = f"{area} {label}"
            print(f"==> {name}", flush=True)
            command = command.format(
                python=f'"{venv_python()}"', temp=f'"{temp / "cases"}"',
                vitest_args=" -- --maxWorkers=1 --testTimeout=20000" if serial else "",
                pytest_workers=1 if serial else 4,
            )
            started = time.monotonic()
            status = run_command(command, base / directory, deadline, env, verbose)
            results.append((name, status, time.monotonic() - started))
            if status != "PASS":
                break
        return results

    with ThreadPoolExecutor(1 if serial else len(areas)) as pool:
        return [row for group in pool.map(run_area, areas) for row in group]


def main() -> int:
    start = time.monotonic()
    if WINDOWS:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument(
        "--staged", action="store_true", help="check only the staged changes in a clean copy"
    )
    parser.add_argument(
        "--serial", action="store_true",
        help="run suites sequentially, one test/build worker each, with a 60-minute budget",
    )
    parser.add_argument("--all", action="store_true", help="run every suite")
    parser.add_argument("--area", action="append", choices=sorted(CHECKS), help="run these suites")
    parser.add_argument(
        "-v", "--verbose", action="store_true", help="also show output from successful checks"
    )
    args = parser.parse_args()

    paths = changed_paths(args.staged) if args.staged or not (args.all or args.area) else []
    if args.area and not args.all:
        areas = [area for area in CHECKS if area in args.area]
    elif args.all or {"scripts/verify.py", ".github/workflows/ci.yml"}.intersection(paths):
        areas = list(CHECKS)
    else:
        areas = [area for area in CHECKS if any(area_of(path) == area for path in paths)]
    if args.staged and not paths:
        print("Nothing is staged.")
        return 1
    if not areas:
        print("No code areas changed (docs or config only): no checks to run.")
        return 0
    verbose = args.verbose or bool(os.environ.get("CI"))
    budget = 3600 if args.serial else BUDGET_SECONDS
    with tempfile.TemporaryDirectory(prefix="mpp-verify-") as folder:
        temp = Path(folder)
        with staged_copy(temp / "source") if args.staged else nullcontext(ROOT) as base:
            results = run_checks(areas, base, temp, start + budget, verbose, args.serial)
    elapsed = time.monotonic() - start
    print(f"\nSummary ({elapsed:.1f}s total, {budget}s budget)")
    for name, status, seconds in results:
        print(f"  {status:<7} {name:<22} {seconds:6.1f}s")
    if elapsed > budget:
        print("Verification exceeded the time budget.")
        return 1
    return 0 if all(status == "PASS" for _, status, _ in results) else 1


if __name__ == "__main__":
    sys.exit(main())
