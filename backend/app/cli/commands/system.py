"""Daemon status and verified release downloads."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from datetime import datetime, timezone
from typing import Optional

import httpx
import typer

from app.cli.client import MppClientError
from app.cli.commands.common import api_call, client
from app.cli.context import get_cli_context
from app.cli.output import emit, emit_error
from app.cli.renderers import render_fields
from app.services.update_checker import UpdateError, get_update_checker

system_app = typer.Typer(help="系统运行状态", no_args_is_help=True)
update_app = typer.Typer(help="检查和下载软件更新", no_args_is_help=True)


def _status_text(data: dict) -> str:
    gpu = data.get("gpu") or {}
    workers = data.get("workers") or {}
    compute = workers.get("gpu") or {}
    downloads = workers.get("downloads") or {}
    disk = data.get("disk") or {}
    errors = data.get("errors") or {}
    lines = [
        f"Version\t{data.get('version', '')}",
        f"PID\t{data.get('pid', '')}",
        f"Started\t{data.get('started_at') or 'unknown'}",
    ]
    if (uptime := data.get("uptime_seconds")) is not None:
        lines.append(f"Uptime\t{uptime}s")
    elif data.get("started_at"):
        try:
            started = datetime.fromisoformat(data["started_at"])
            uptime = max(0, int((datetime.now(started.tzinfo) - started).total_seconds()))
            lines.append(f"Uptime\t{uptime}s")
        except ValueError:
            pass
    devices = gpu.get("devices") or []
    for device in devices:
        lines.append(
            f"GPU {device.get('index', '')}\t{device.get('name', '')}\t"
            f"VRAM {device.get('memory_used_mb')}/{device.get('memory_total_mb')} MiB"
        )
    if not devices:
        lines.append(f"GPU telemetry\t{gpu.get('error') or 'unavailable'}")
    if gpu.get("mpp_reserved_mb") is not None:
        lines.append(f"MPP reserved VRAM\t{gpu['mpp_reserved_mb']} MiB")
    models = data.get("models") or []
    lines.append(f"Loaded models\t{len(models)}")
    lines.extend(f"  {model.get('kind', '')}\t{model.get('name', '')}" for model in models)
    lines.extend(
        [
            f"Active compute workers\t{int(bool(compute.get('busy')))}",
            f"Active downloads\t{downloads.get('active', 0)}/{downloads.get('slots', 0)}",
            f"Queued tasks\t{workers.get('waiting', 0)}",
            f"Paused tasks\t{workers.get('paused', 0)}",
            f"Disk\t{disk.get('path', '')}\t{_disk_space(disk)}",
            f"Failed tasks (24h)\t{data.get('failed_tasks_24h', 0)}",
            f"Logged errors (24h)\t{errors.get('count', 0)}",
        ]
    )
    for entry in errors.get("recent") or []:
        lines.append(
            f"  {entry.get('time', '')}\t{entry.get('event') or entry.get('module', '')}\t"
            f"{entry.get('message', '')} ({entry.get('count', 1)})"
        )
    return "\n".join(lines)


def _disk_space(disk: dict) -> str:
    if disk.get("total") is None:
        return disk.get("error") or "unavailable"
    return (
        f"{disk['used'] / 1024**3:.2f} GiB used / {disk['total'] / 1024**3:.2f} GiB total, "
        f"{disk['free'] / 1024**3:.2f} GiB free"
    )


@system_app.command("status")
def status():
    """显示 GPU、模型、队列、磁盘、运行时间和最近错误。"""
    api = client()
    data = api_call(api.get_system_status)
    emit(data, text=lambda: _status_text(data))


def _direct_update(operation: Callable[[], Awaitable[dict]]) -> dict:
    try:
        async def run() -> dict:
            return await operation()

        return asyncio.run(run())
    except UpdateError as exc:
        raise MppClientError(
            "invalid_request" if exc.status_code == 400 else "server_error",
            str(exc),
            exit_code=2 if exc.status_code == 400 else 1,
            retryable=exc.status_code >= 500,
        ) from exc


def _update_request(
    remote: Callable[[], dict], local: Callable[[], Awaitable[dict]]
) -> dict:
    try:
        return remote()
    except MppClientError as exc:
        ctx = get_cli_context()
        if (
            not ctx.is_local
            or ctx.remote_preference is True
            or not isinstance(exc.__cause__, (httpx.ConnectError, httpx.ConnectTimeout))
        ):
            raise
        return _direct_update(local)


@update_app.command("check")
def check(force: bool = typer.Option(False, "--force")):
    """查询最新版本和可下载的发布文件。"""
    api = client()
    data = api_call(lambda: _update_request(
        lambda: api.check_update(force=force), lambda: get_update_checker().check(force=force)
    ))
    fields = {
        key: data.get(key)
        for key in (
            "current_version",
            "latest_version",
            "update_available",
            "release_url",
        )
    }
    assets = [
        f"{asset.get('name', '')}\t{asset.get('size', 0)} bytes"
        + ("\tRecommended" if asset.get("recommended") else "")
        for asset in data.get("assets") or []
    ]
    emit(data, text="\n".join([render_fields(fields), *assets]))


@update_app.command("download")
def download(asset: Optional[str] = typer.Option(None, "--asset")):
    """下载并校验发布包，显示保存路径和安装说明。"""
    api = client()
    data = api_call(lambda: _update_request(
        lambda: api.download_update(asset), lambda: get_update_checker().download(asset)
    ))
    emit(
        data,
        text=lambda: render_fields(
            {
                key: data.get(key)
                for key in (
                    "path",
                    "sha256",
                    "instructions",
                )
            }
        ),
    )


@update_app.command("auto-download")
def auto_download(
    force: bool = typer.Option(False, "--force", help="立即检查，跳过节流"),
    daily: bool = typer.Option(False, "--daily", help="定时任务按本地日历日期节流"),
):
    """每天检查一次 GitHub Release，并在本机下载、校验推荐更新包。"""
    ctx = get_cli_context()
    if not ctx.is_local or ctx.remote_preference is True:
        emit_error(
            "local_update_only", "请使用 mpp --local update auto-download 更新本机。", exit_code=2
        )
    data = api_call(lambda: _direct_update(
        lambda: get_update_checker().auto_download(force=force, daily=daily)
    ))
    fields = dict(data)
    if data["status"] == "skipped":
        fields["next_check_at"] = datetime.fromtimestamp(
            data["next_check_at"], timezone.utc
        ).isoformat()
    emit(data, text=lambda: render_fields(fields))


@update_app.command("schedule")
def schedule(
    enable: bool = typer.Option(False, "--enable", help="安装每日任务"),
    disable: bool = typer.Option(False, "--disable", help="移除每日任务"),
    status: bool = typer.Option(False, "--status", help="查询每日任务"),
):
    """管理当前用户的本机每日更新任务。"""
    from app.cli.update_schedule import UpdateAction, configure_schedule

    if sum((enable, disable, status)) != 1:
        emit_error(
            "invalid_schedule_action", "请选择 --enable、--disable 或 --status。", exit_code=2
        )
    action: UpdateAction = "enable" if enable else "disable" if disable else "status"
    data = api_call(lambda: configure_schedule(action))
    emit(data, text=lambda: render_fields(data))


@update_app.command("install")
def install(
    asset: Optional[str] = typer.Option(None, "--asset", help="指定要安装的发布包文件名"),
    interactive: bool = typer.Option(False, "--interactive", help="显示安装向导而非静默覆盖安装"),
    dry_run: bool = typer.Option(False, "--dry-run", help="仅下载校验并输出安装命令，不实际执行"),
):
    """下载、校验最新 GitHub Release 桌面安装包并覆盖安装到本机。"""
    import subprocess
    import sys

    ctx = get_cli_context()
    if not ctx.is_local or ctx.remote_preference is True:
        emit_error(
            "local_update_only", "请使用 mpp --local update install 在本机安装更新。", exit_code=2
        )
    data = api_call(lambda: _direct_update(lambda: get_update_checker().download(asset)))
    installer_path = str(data.get("path") or "")
    asset_name = str(data.get("asset_name") or "")

    if sys.platform == "win32":
        if not asset_name.endswith("-Setup.exe"):
            emit_error(
                "unsupported_installer",
                f"当前更新包 {asset_name} 不是 Windows 安装版（-Setup.exe），无法自动覆盖安装。",
                exit_code=2,
            )
        command = [installer_path] if interactive else [installer_path, "/S"]
    elif sys.platform == "darwin":
        if not asset_name.endswith(".dmg"):
            emit_error(
                "unsupported_installer",
                f"当前更新包 {asset_name} 不是 macOS 镜像（.dmg）。",
                exit_code=2,
            )
        command = ["open", installer_path]
    else:
        emit_error(
            "unsupported_platform",
            f"平台 {sys.platform} 请按安装说明手动解压覆盖：{data.get('instructions', '')}",
            exit_code=2,
        )

    result = {
        **data,
        "command": command,
        "installed": False,
        "dry_run": dry_run,
    }
    if not dry_run:
        completed = subprocess.run(command, check=False)
        if completed.returncode != 0:
            emit_error(
                "installer_failed",
                f"安装程序退出码异常：{completed.returncode}",
                exit_code=1,
            )
        result["installed"] = True
    emit(
        result,
        text=lambda: render_fields(
            {
                "version": result.get("version"),
                "path": result.get("path"),
                "sha256": result.get("sha256"),
                "installed": result.get("installed"),
                "dry_run": result.get("dry_run"),
            }
        ),
    )
