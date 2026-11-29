"""Install and run the local daily Release check through the OS scheduler."""

from __future__ import annotations

import os
import plistlib
import re
import subprocess
import sys
import tempfile
from contextlib import redirect_stderr, redirect_stdout
from datetime import date
from pathlib import Path, PurePath
from typing import Literal
from xml.etree import ElementTree as ET

from app.cli.context import DEFAULT_SERVER_URL
from app.core.atomic_file import atomic_write_text

WINDOWS_TASK = "MPP-GitHub-DailyUpdate"
LAUNCH_AGENT = "com.mediaprocesspipeline.daily-update"
SYSTEMD_TIMER = "mpp-update.timer"
TASK_NS = "http://schemas.microsoft.com/windows/2004/02/mit/task"
BACKEND = Path(__file__).resolve().parents[2]
UpdateAction = Literal["enable", "disable", "status"]
COMMAND = [
    "--server", DEFAULT_SERVER_URL, "--no-input", "--json", "update", "auto-download", "--daily"
]


def windows_task_xml(pythonw: PurePath, directory: PurePath, sid: str, today: date) -> bytes:
    task = ET.Element("Task", version="1.2", xmlns=TASK_NS)
    trigger = ET.SubElement(ET.SubElement(task, "Triggers"), "CalendarTrigger")
    ET.SubElement(trigger, "StartBoundary").text = f"{today.isoformat()}T04:00:00"
    ET.SubElement(ET.SubElement(trigger, "ScheduleByDay"), "DaysInterval").text = "1"

    principal = ET.SubElement(ET.SubElement(task, "Principals"), "Principal", id="CurrentUser")
    ET.SubElement(principal, "UserId").text = sid
    ET.SubElement(principal, "LogonType").text = "InteractiveToken"
    ET.SubElement(principal, "RunLevel").text = "LeastPrivilege"

    settings = ET.SubElement(task, "Settings")
    for key, value in {
        "MultipleInstancesPolicy": "IgnoreNew",
        "DisallowStartIfOnBatteries": "false",
        "StopIfGoingOnBatteries": "false",
        "StartWhenAvailable": "true",
        "ExecutionTimeLimit": "PT2H",
    }.items():
        ET.SubElement(settings, key).text = value

    action = ET.SubElement(ET.SubElement(task, "Actions", Context="CurrentUser"), "Exec")
    ET.SubElement(action, "Command").text = str(pythonw)
    ET.SubElement(action, "Arguments").text = "-m app.cli.update_schedule"
    ET.SubElement(action, "WorkingDirectory").text = str(directory)
    return ET.tostring(task, encoding="utf-16", xml_declaration=True)


def launch_agent_plist(python: PurePath, directory: PurePath) -> str:
    return plistlib.dumps({
        "Label": LAUNCH_AGENT,
        "ProgramArguments": [str(python), "-m", "app.cli", *COMMAND],
        "WorkingDirectory": str(directory),
        "StartCalendarInterval": {"Hour": 4, "Minute": 0},
        "StandardOutPath": str(Path.home() / "Library/Logs/MPP-DailyUpdate.log"),
        "StandardErrorPath": str(Path.home() / "Library/Logs/MPP-DailyUpdate.log"),
    }).decode("utf-8")


def systemd_units(python: PurePath, directory: PurePath) -> dict[str, str]:
    def unit_path(path: PurePath) -> str:
        escaped = str(path).replace("\\", "\\\\").replace('"', '\\"')
        escaped = escaped.replace("\n", "\\n").replace("\r", "\\r").replace("%", "%%")
        return f'"{escaped}"'

    working_directory = str(directory).replace("%", "%%")
    if "\n" in working_directory or "\r" in working_directory:
        raise ValueError("systemd 工作目录不能包含换行符")
    command = " ".join([f":{unit_path(python)}", "-m", "app.cli", *COMMAND])
    return {
        "mpp-update.service": (
            "[Unit]\nDescription=Check and download MediaProcessPipeline updates\n\n"
            "[Service]\nType=oneshot\n"
            f"WorkingDirectory={working_directory}\nExecStart={command}\n"
        ),
        SYSTEMD_TIMER: (
            "[Unit]\nDescription=Check for MediaProcessPipeline updates daily\n\n"
            "[Timer]\nOnCalendar=daily\nPersistent=true\n\n"
            "[Install]\nWantedBy=timers.target\n"
        ),
    }


def _run(*args: str, check: bool = True) -> subprocess.CompletedProcess[str]:
    result = subprocess.run(
        args, stdin=subprocess.DEVNULL, capture_output=True, text=True, errors="replace",
        creationflags=subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0,
    )
    if check and result.returncode:
        detail = (result.stderr or result.stdout).strip()
        raise OSError(f"{args[0]} exited with status {result.returncode}: {detail}")
    return result


def _windows(action: UpdateAction, python: Path) -> bool:
    if action == "enable":
        pythonw = python.with_name("pythonw.exe")
        if not pythonw.is_file():
            raise OSError(f"未找到无窗口 Python 解释器 {pythonw}")
        identity = _run("whoami.exe", "/user", "/fo", "csv", "/nh").stdout
        sid = re.search(r"\bS-\d+(?:-\d+)+\b", identity)
        if not sid:
            raise OSError("无法获取当前 Windows 用户的 SID")
        with tempfile.TemporaryDirectory(prefix="mpp-schedule-") as directory:
            xml = Path(directory) / "task.xml"
            xml.write_bytes(windows_task_xml(pythonw, BACKEND, sid[0], date.today()))
            _run("schtasks.exe", "/Create", "/TN", WINDOWS_TASK, "/XML", str(xml), "/F")
        return True

    query = _run("schtasks.exe", "/Query", "/TN", WINDOWS_TASK, "/XML", "/HRESULT", check=False)
    if query.returncode & 0xffffffff == 0x80070002:
        return False
    if query.returncode:
        raise OSError((query.stderr or query.stdout).strip())
    if action == "disable":
        _run("schtasks.exe", "/Delete", "/TN", WINDOWS_TASK, "/F")
        return False
    task = ET.fromstring(query.stdout)
    return task.findtext(f"{{{TASK_NS}}}Settings/{{{TASK_NS}}}Enabled", "true") == "true"


def _mac(action: UpdateAction, python: Path) -> bool:
    domain = f"gui/{os.getuid()}"
    target = f"{domain}/{LAUNCH_AGENT}"
    plist = Path.home() / "Library/LaunchAgents" / f"{LAUNCH_AGENT}.plist"
    loaded = _run("launchctl", "print", target, check=False).returncode == 0
    if action == "status":
        return loaded
    if loaded:
        _run("launchctl", "bootout", target)
    if action == "disable":
        plist.unlink(missing_ok=True)
        return False
    _run("launchctl", "enable", target)
    (Path.home() / "Library/Logs").mkdir(parents=True, exist_ok=True)
    atomic_write_text(plist, launch_agent_plist(python, BACKEND))
    _run("launchctl", "bootstrap", domain, str(plist))
    return True


def _linux(action: UpdateAction, python: Path) -> bool:
    config = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
    units = config / "systemd/user"
    files = systemd_units(python, BACKEND)
    timer = units / SYSTEMD_TIMER
    cmd = ("systemctl", "--user")
    if action == "status":
        state = _run(*cmd, "show", "-p", "UnitFileState", "-p", "ActiveState", SYSTEMD_TIMER)
        return {"UnitFileState=enabled", "ActiveState=active"} <= set(state.stdout.splitlines())
    if action == "disable":
        if timer.exists():
            _run(*cmd, "disable", "--now", SYSTEMD_TIMER)
        installed = [units / name for name in files if (units / name).exists()]
        for unit in installed:
            unit.unlink(missing_ok=True)
        if installed:
            _run(*cmd, "daemon-reload")
        return False
    for name, contents in files.items():
        atomic_write_text(units / name, contents)
    _run(*cmd, "daemon-reload")
    _run(*cmd, "enable", "--now", SYSTEMD_TIMER)
    return True


def configure_schedule(action: UpdateAction) -> dict:
    python = Path(sys.executable).absolute()
    if sys.platform == "win32":
        name, enabled = WINDOWS_TASK, _windows(action, python)
    elif sys.platform == "darwin":
        name, enabled = LAUNCH_AGENT, _mac(action, python)
    elif sys.platform.startswith("linux"):
        if not Path("/run/systemd/system").is_dir():
            raise OSError("当前系统未使用 systemd，请按 docs/cli.md 配置 crontab。")
        name, enabled = SYSTEMD_TIMER, _linux(action, python)
    else:
        raise OSError("当前平台不支持此计划任务。Android 请按 docs/android-capacitor.md 配置更新。")
    return {"platform": sys.platform, "name": name, "enabled": enabled}


def _scheduled_windows_update() -> None:
    from app.cli import _entry
    from app.core.paths import get_workspace_paths

    directory = get_workspace_paths().temporary("updates")
    directory.mkdir(parents=True, exist_ok=True)
    with (directory / "daily-update.log").open("w", encoding="utf-8") as log:
        with redirect_stdout(log), redirect_stderr(log):
            sys.argv = ["mpp", *COMMAND]
            _entry()


if __name__ == "__main__":
    _scheduled_windows_update()

