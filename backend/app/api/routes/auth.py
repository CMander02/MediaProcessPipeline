"""Browser session authentication and capability discovery routes."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel
from starlette.concurrency import run_in_threadpool

from app.core.compute_device import detect_host_capabilities
from app.core.security import (
    SESSION_COOKIE_NAME,
    constant_time_token_matches,
    filesystem_access_allowed,
    is_local_request,
    request_is_authenticated,
)
from app.core.settings import get_runtime_settings


router = APIRouter(tags=["access"])


class UnlockRequest(BaseModel):
    token: str
    client: str | None = None


def _access_status(request: Request) -> dict[str, object]:
    settings = get_runtime_settings()
    local = is_local_request(request)
    return {
        "required": bool(settings.api_token),
        "authenticated": request_is_authenticated(request, settings.api_token),
        "mode": "local" if local else "remote",
    }


@router.get("/auth/status")
async def auth_status(request: Request):
    return _access_status(request)


@router.post("/auth/unlock")
async def auth_unlock(payload: UnlockRequest, request: Request, response: Response):
    settings = get_runtime_settings()
    if settings.api_token and not constant_time_token_matches(payload.token.strip(), settings.api_token):
        raise HTTPException(status_code=401, detail="访问令牌无效。")

    if settings.api_token:
        native_client = payload.client == "android"
        response.set_cookie(
            key=SESSION_COOKIE_NAME,
            value=settings.api_token,
            max_age=60 * 60 * 24 * 30,
            httponly=True,
            secure=request.url.scheme == "https",
            samesite="none" if native_client and request.url.scheme == "https" else "strict",
            path="/",
        )
    return _access_status_with_auth(request, authenticated=True)


def _access_status_with_auth(request: Request, *, authenticated: bool) -> dict[str, object]:
    settings = get_runtime_settings()
    return {
        "required": bool(settings.api_token),
        "authenticated": authenticated,
        "mode": "local" if is_local_request(request) else "remote",
    }


@router.post("/auth/logout")
async def auth_logout(request: Request, response: Response):
    response.delete_cookie(
        SESSION_COOKIE_NAME,
        path="/",
        secure=request.url.scheme == "https",
        httponly=True,
        samesite="strict",
    )
    status = _access_status(request)
    status["authenticated"] = not bool(get_runtime_settings().api_token)
    return status


@router.get("/capabilities")
async def capabilities(request: Request, include_compute: bool = True):
    settings = get_runtime_settings()
    local = is_local_request(request)
    filesystem = filesystem_access_allowed(request, settings)
    result = {
        "mode": "local" if local else "remote",
        "required": bool(settings.api_token),
        "authenticated": request_is_authenticated(request, settings.api_token),
        "url_submission": True,
        "workflow_version": 2,
        "single_output_rerun": True,
        "task_media_retention": True,
        "browser_file_upload": True,
        "browser_folder_upload": True,
        "task_control": True,
        "settings": True,
        "filesystem_browse": filesystem,
        "local_path_submission": filesystem,
        "open_local_folder": filesystem,
        "archive_mutation": True,
    }
    # Phones never choose local compute devices. Their access check can finish
    # without waiting for a server-side accelerator probe.
    if include_compute:
        result["compute_capabilities"] = (
            await run_in_threadpool(detect_host_capabilities)
        ).as_dict()
    return result
