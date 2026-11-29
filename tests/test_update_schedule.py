from __future__ import annotations

import configparser
import plistlib
import shlex
import sys
from datetime import date
from pathlib import Path, PurePosixPath, PureWindowsPath
from xml.etree import ElementTree as ET

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from app.cli import update_schedule as schedule

ROOT = Path(__file__).resolve().parents[1]
SCHEDULED_ARGS = ["--server", "http://localhost:18000", "--no-input",
                  "--json", "update", "auto-download", "--daily"]


def test_windows_runs_one_daily_windowless_task_with_catchup():
    python = PureWindowsPath(r"C:\MPP 安装 & data\.venv\Scripts\pythonw.exe")
    directory = PureWindowsPath(r"C:\MPP 安装 & data\backend")
    xml = ET.fromstring(schedule.windows_task_xml(
        python, directory, "S-1-5-21-10", date(2026, 11, 29)
    ))
    ns = {"": schedule.TASK_NS}
    assert len(xml.findall("Triggers/*", ns)) == 1
    assert xml.findtext("Triggers/CalendarTrigger/StartBoundary", namespaces=ns) == (
        "2026-11-29T04:00:00"
    )
    assert xml.findtext("Triggers/CalendarTrigger/ScheduleByDay/DaysInterval", namespaces=ns) == "1"
    assert xml.findtext("Settings/StartWhenAvailable", namespaces=ns) == "true"
    assert xml.findtext("Settings/MultipleInstancesPolicy", namespaces=ns) == "IgnoreNew"
    assert xml.findtext("Principals/Principal/LogonType", namespaces=ns) == "InteractiveToken"
    assert xml.findtext("Actions/Exec/Command", namespaces=ns) == str(python)
    assert xml.findtext("Actions/Exec/WorkingDirectory", namespaces=ns) == str(directory)
    assert xml.findtext("Actions/Exec/Arguments", namespaces=ns) == "-m app.cli.update_schedule"
    assert schedule.COMMAND == SCHEDULED_ARGS


def test_launch_agent_template_and_generated_job_are_daily(monkeypatch, tmp_path):
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    directory = PurePosixPath("/Users/test/MPP 安装/backend")
    python = directory.parent / ".venv/bin/python"
    job = plistlib.loads(schedule.launch_agent_plist(python, directory).encode("utf-8"))
    assert job["Label"] == schedule.LAUNCH_AGENT
    assert job["ProgramArguments"] == [str(python), "-m", "app.cli", *SCHEDULED_ARGS]
    assert job["WorkingDirectory"] == str(directory)
    assert job["StartCalendarInterval"] == {"Hour": 4, "Minute": 0}
    with (ROOT / "deploy/launchd" / f"{schedule.LAUNCH_AGENT}.plist").open("rb") as file:
        template = plistlib.load(file)
    assert template["Label"] == job["Label"]
    assert template["ProgramArguments"][1:] == job["ProgramArguments"][1:]
    assert template["StartCalendarInterval"] == job["StartCalendarInterval"]


def test_systemd_timer_and_service_templates_are_daily_and_persistent():
    directory = PurePosixPath("/opt/Media 100%")
    python = directory / ".venv/bin/python"
    units = schedule.systemd_units(python, directory / "backend")
    timer = configparser.ConfigParser(interpolation=None)
    timer.read_string(units["mpp-update.timer"])
    assert timer["Timer"]["OnCalendar"] == "daily"
    assert timer["Timer"].getboolean("Persistent")
    assert timer["Install"]["WantedBy"] == "timers.target"
    assert (ROOT / "deploy/systemd/mpp-update.timer").read_text() == units["mpp-update.timer"]
    service = configparser.ConfigParser(interpolation=None)
    service.read_string(units["mpp-update.service"])
    assert service["Service"]["Type"] == "oneshot"
    assert service["Service"]["WorkingDirectory"] == "/opt/Media 100%%/backend"
    assert shlex.split(service["Service"]["ExecStart"]) == [
        f":{str(python).replace('%', '%%')}", "-m", "app.cli", *SCHEDULED_ARGS,
    ]
    system = configparser.ConfigParser(interpolation=None)
    system.read(ROOT / "deploy/systemd/mpp-update.service")
    assert system["Service"]["User"] == "mpp"
    assert shlex.split(system["Service"]["ExecStart"])[1:] == ["-m", "app.cli", *SCHEDULED_ARGS]

