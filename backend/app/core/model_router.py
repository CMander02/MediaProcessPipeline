"""Pure model binding helpers for backend routing decisions.

The helpers in this module do not create clients, read global settings, or
start pipeline work. They convert a RuntimeSettings instance plus task options
into explicit binding records that services can inspect or test.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from app.core.settings import RuntimeSettings

LLM_STAGES = {"analyze", "polish", "summary", "mindmap"}
LOCAL_ASR_PROVIDERS = {"moss_cpp", "llama_cpp", "sherpa_onnx"}
ASR_PROVIDERS = LOCAL_ASR_PROVIDERS | {"siliconflow", "groq"}

_DEFAULT_SHERPA_MODEL = "qwen3-asr-0.6b-int8"
_DEFAULT_DEEPSEEK_API_BASE = "https://api.deepseek.com"
_DEFAULT_SILICONFLOW_VLM_MODEL = "Qwen/Qwen3.5-4B"
_LEGACY_VLM_DEFAULT_MODELS = {"qwen2.5-vl-7b-instruct"}

_MODEL_TYPE_ENDPOINT_PATHS = {
    "llm": "/chat/completions",
    "vlm": "/chat/completions",
    "embedding": "/embeddings",
    "rerank": "/rerank",
    "asr": "/audio/transcriptions",
}

_MODEL_TYPE_API_KINDS = {
    "llm": "chat",
    "vlm": "vision_chat",
    "embedding": "embedding",
    "rerank": "rerank",
    "asr": "audio_transcription",
}


@dataclass(frozen=True)
class LLMBinding:
    """Resolved LLM call target and provider-specific request kwargs."""

    provider: str
    stage: str
    transport: str
    model: str = ""
    api_base: str = ""
    api_key: str = ""
    configured: bool = True
    reason: str = ""
    fallback_from: str = ""
    request_kwargs: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class ASRBinding:
    """Resolved ASR target for a task's transcription step."""

    provider: str
    source: str
    model: str
    api_base: str = ""
    api_key: str = ""
    language: str | None = None
    diarize: bool = True
    num_speakers: int | None = None
    chunk_strategy: str | None = None
    configured: bool = True
    reason: str = ""
    request_kwargs: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class EndpointBinding:
    """Resolved OpenAI-compatible endpoint for VLM or embeddings."""

    capability: str
    model: str
    api_base: str
    api_key: str
    configured: bool
    enabled: bool = True
    reason: str = ""
    request_kwargs: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class ServiceModelBinding:
    """Resolved registry model endpoint for provider-level model lists."""

    connection_id: str
    model_id: str
    model_type: str
    api_base: str
    api_key: str
    endpoint: str
    configured: bool
    enabled: bool = True
    reason: str = ""
    request_kwargs: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class ProviderModelBinding:
    """Resolved provider inventory model endpoint."""

    provider_id: str
    provider_type: str
    model_id: str
    model_type: str
    api_base: str
    api_key: str
    endpoint: str
    configured: bool
    enabled: bool = True
    reason: str = ""
    request_kwargs: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class PipelineModelBindings:
    """Resolved model-facing branches for a pipeline task."""

    branch: str
    transcript_source: str
    run_separation: bool
    run_asr: bool
    run_subtitle_processor: bool
    run_polish: bool
    run_analysis: bool
    run_vlm: bool
    run_kb_index: bool
    asr: ASRBinding | None = None
    polish: LLMBinding | None = None
    llm_stages: dict[str, LLMBinding] = field(default_factory=dict)
    vlm: EndpointBinding | None = None
    embedding: EndpointBinding | None = None
    notes: dict[str, Any] = field(default_factory=dict)


def _clean_text(value: Any) -> str:
    return "" if value is None else str(value).strip()


def _normalize_provider(provider: str | None) -> str:
    return _clean_text(provider).lower()


def _looks_like_gguf_path(value: str) -> bool:
    normalized = value.replace("\\", "/").lower()
    return (
        normalized.endswith(".gguf")
        or normalized.startswith("/")
        or normalized.startswith("~/")
        or ":/" in normalized
    )


def _normalize_stage(stage: str) -> str:
    normalized = _clean_text(stage).lower() or "polish"
    return normalized if normalized in LLM_STAGES else "polish"


def _openai_compatible_api_key(value: str) -> str:
    return value or "not-needed"


def _active_custom_profile(rt: RuntimeSettings) -> dict[str, str]:
    """Return the active custom profile, falling back to legacy custom_* fields."""

    profiles: list[dict[str, str]] = []
    for profile in rt.custom_llm_profiles:
        data = profile.model_dump() if hasattr(profile, "model_dump") else dict(profile)
        profiles.append(
            {
                "id": _clean_text(data.get("id")),
                "name": _clean_text(data.get("name")),
                "api_base": _clean_text(data.get("api_base")),
                "model": _clean_text(data.get("model")),
                "api_key": _clean_text(data.get("api_key")),
            }
        )

    if profiles:
        active_id = _clean_text(rt.custom_active_profile_id)
        active = next((profile for profile in profiles if profile["id"] == active_id), profiles[0])
        return active

    return {
        "id": _clean_text(rt.custom_active_profile_id) or "default",
        "name": _clean_text(rt.custom_name) or "Custom",
        "api_base": _clean_text(rt.custom_api_base),
        "model": _clean_text(rt.custom_model),
        "api_key": _clean_text(rt.custom_api_key),
    }


def _deepseek_stage_values(rt: RuntimeSettings, stage: str) -> tuple[str, str, str]:
    stage = _normalize_stage(stage)
    stage_map = {
        "analyze": (
            rt.deepseek_analyze_model,
            rt.deepseek_analyze_thinking,
            rt.deepseek_analyze_effort,
        ),
        "polish": (
            rt.deepseek_polish_model,
            rt.deepseek_polish_thinking,
            rt.deepseek_polish_effort,
        ),
        "summary": (
            rt.deepseek_summary_model,
            rt.deepseek_summary_thinking,
            rt.deepseek_summary_effort,
        ),
        "mindmap": (
            rt.deepseek_mindmap_model,
            rt.deepseek_mindmap_thinking,
            rt.deepseek_mindmap_effort,
        ),
    }
    return stage_map[stage]


def _native_llm_issue(rt: RuntimeSettings, provider_id: str, model_id: str) -> str:
    """Native adapters also honor the switches in the provider registry."""
    if provider_id in (rt.deleted_provider_ids or []):
        return "provider was removed"
    provider = _find_provider(rt, provider_id)
    if provider and not provider.get("enabled", True):
        return "provider is disabled"
    selected = _find_provider_model(provider, model_id) if model_id else None
    if selected and not selected.get("enabled", True):
        return "model is disabled"
    return ""


def resolve_deepseek_llm_binding(rt: RuntimeSettings, stage: str = "polish") -> LLMBinding:
    """Resolve DeepSeek native v4 options for a given LLM stage."""

    normalized_stage = _normalize_stage(stage)
    model, thinking, effort = _deepseek_stage_values(rt, normalized_stage)
    stage_binding = _stage_runtime_binding(rt, normalized_stage)
    if (
        _canonical_provider_id(stage_binding.get("provider_id")) == "deepseek"
        and stage_binding.get("model_id")
    ):
        model = stage_binding["model_id"]
    thinking_type = "enabled" if _normalize_provider(thinking) == "enabled" else "disabled"
    api_base = _clean_text(rt.deepseek_api_base) or _DEFAULT_DEEPSEEK_API_BASE
    request_kwargs: dict[str, Any] = {
        "model": model,
        "api_key": rt.deepseek_api_key,
        "api_base": api_base,
        "extra_body": {"thinking": {"type": thinking_type}},
    }
    if thinking_type == "enabled" and effort:
        request_kwargs["reasoning_effort"] = effort

    issue = _native_llm_issue(rt, "deepseek", model)
    configured = bool(rt.deepseek_api_key and model and not issue)
    return LLMBinding(
        provider="deepseek",
        stage=normalized_stage,
        transport="openai_sdk",
        model=model,
        api_base=api_base,
        api_key=rt.deepseek_api_key,
        configured=configured,
        reason="" if configured else issue or "deepseek_api_key or stage model is empty",
        request_kwargs=request_kwargs,
    )


def resolve_llm_binding(
    rt: RuntimeSettings,
    provider_override: str = "",
    stage: str = "polish",
) -> LLMBinding:
    """Resolve an LLM provider binding without applying polish-local fallback."""

    normalized_stage = _normalize_stage(stage)
    configured_stage_binding = _stage_runtime_binding(rt, normalized_stage)
    override_provider = _canonical_provider_id(provider_override)
    stage_provider = _canonical_provider_id(
        configured_stage_binding.get("provider_id")
    )
    stage_binding = (
        configured_stage_binding
        if not override_provider or override_provider == stage_provider
        else {}
    )
    provider = (
        override_provider
        or _canonical_provider_id(stage_binding.get("provider_id"))
        or _normalize_provider(rt.llm_provider)
    )
    bound_model = _clean_text(stage_binding.get("model_id")) if stage_binding else ""

    provider_binding = _llm_binding_from_provider(rt, provider, bound_model, normalized_stage)
    if provider_binding is not None:
        return provider_binding

    if provider == "local":
        model_path = _clean_text(rt.local_llm_model_path)
        engine = _clean_text(rt.local_llm_engine).lower() or "transformers"
        alias = bound_model or _clean_text(rt.local_llm_name) or "Local LLM"
        local_kwargs = {
            "local_engine": engine,
            "binary_path": _clean_text(rt.llama_cpp_binary_path),
            "model_path": model_path,
            "mmproj_path": _clean_text(rt.local_llm_mmproj_path) if normalized_stage == "vision" else "",
            "alias": alias,
            "device": rt.local_llm_device,
            "dtype": rt.local_llm_dtype,
            "ctx": rt.local_llm_n_ctx,
            "n_batch": rt.local_llm_n_batch,
            "kv_unified": True,
            "n_gpu_layers": rt.local_llm_n_gpu_layers,
            "parallel": rt.local_llm_concurrency,
            "timeout_sec": rt.local_llm_timeout_sec,
            "startup_timeout_sec": rt.local_llm_timeout_sec,
            "keepalive_sec": rt.local_llm_keepalive_sec,
            "max_new_tokens": rt.local_llm_max_new_tokens,
            "enable_thinking": rt.local_llm_thinking,
        }
        return LLMBinding(
            provider="local",
            stage=normalized_stage,
            transport="llama_cpp" if engine == "llama_cpp" else "local",
            model=alias if engine == "llama_cpp" else model_path,
            configured=bool(model_path),
            reason="" if model_path else "local_llm_model_path is empty",
            request_kwargs=local_kwargs,
        )

    if provider == "deepseek":
        return resolve_deepseek_llm_binding(rt, normalized_stage)

    if provider == "anthropic":
        model_name = bound_model or rt.anthropic_model or "claude-sonnet-4-6"
        request_kwargs: dict[str, Any] = {
            "model": f"anthropic/{model_name}",
            "api_key": rt.anthropic_api_key,
            "num_retries": 3,
        }
        if rt.anthropic_api_base:
            request_kwargs["api_base"] = rt.anthropic_api_base
        issue = _native_llm_issue(rt, "anthropic", model_name)
        configured = bool(rt.anthropic_api_key and model_name and not issue)
        return LLMBinding(
            provider="anthropic",
            stage=normalized_stage,
            transport="litellm",
            model=request_kwargs["model"],
            api_base=rt.anthropic_api_base,
            api_key=rt.anthropic_api_key,
            configured=configured,
            reason="" if configured else issue or "anthropic_api_key or anthropic_model is empty",
            request_kwargs=request_kwargs,
        )

    if provider == "openai":
        model_name = bound_model or rt.openai_model or "gpt-4o"
        request_kwargs = {
            "model": f"openai/{model_name}",
            "api_key": rt.openai_api_key,
            "num_retries": 3,
        }
        if rt.openai_api_base:
            request_kwargs["api_base"] = rt.openai_api_base
        issue = _native_llm_issue(rt, "openai", model_name)
        configured = bool(rt.openai_api_key and model_name and not issue)
        return LLMBinding(
            provider="openai",
            stage=normalized_stage,
            transport="litellm",
            model=request_kwargs["model"],
            api_base=rt.openai_api_base,
            api_key=rt.openai_api_key,
            configured=configured,
            reason="" if configured else issue or "openai_api_key or openai_model is empty",
            request_kwargs=request_kwargs,
        )

    if provider == "custom":
        profile = _active_custom_profile(rt)
        api_base = profile["api_base"]
        model_name = bound_model or profile["model"]
        api_key = _openai_compatible_api_key(profile["api_key"])
        configured = bool(api_base and model_name)
        return LLMBinding(
            provider="custom",
            stage=normalized_stage,
            transport="litellm",
            model=f"openai/{model_name}" if model_name else "",
            api_base=api_base,
            api_key=api_key,
            configured=configured,
            reason="" if configured else "custom api_base or model is empty",
            request_kwargs={
                "model": f"openai/{model_name}" if model_name else "",
                "api_key": api_key,
                "api_base": api_base,
                "custom_llm_provider": "openai",
                "num_retries": 3,
            },
        )

    return LLMBinding(
        provider=provider or "unknown",
        stage=normalized_stage,
        transport="disabled",
        configured=False,
        reason=f"unsupported llm provider: {provider or 'empty'}",
    )


def resolve_polish_llm_binding(rt: RuntimeSettings) -> LLMBinding:
    """Resolve the provider used by polish_text, including local fallback."""

    stage_binding = _stage_runtime_binding(rt, "polish")
    bound_provider = _canonical_provider_id(stage_binding.get("provider_id"))
    if bound_provider and bound_provider != "local":
        return resolve_llm_binding(rt, stage="polish")

    polish_provider = _normalize_provider(rt.polish_provider)
    if polish_provider == "local":
        local = resolve_llm_binding(rt, provider_override="local", stage="polish")
        if local.configured:
            return local
        fallback = resolve_llm_binding(rt, stage="polish")
        if fallback.provider != "local":
            return LLMBinding(
                provider=fallback.provider,
                stage=fallback.stage,
                transport=fallback.transport,
                model=fallback.model,
                api_base=fallback.api_base,
                api_key=fallback.api_key,
                configured=fallback.configured,
                reason=fallback.reason,
                fallback_from="local",
                request_kwargs=fallback.request_kwargs,
            )
        return local

    return resolve_llm_binding(rt, provider_override=polish_provider, stage="polish")


def _normalize_siliconflow_base(api_base: str) -> str:
    base = api_base.rstrip("/")
    if base and not base.endswith("/v1") and "/v" not in base:
        return f"{base}/v1"
    return base


def _base_with_optional_v1(api_base: str) -> str:
    base = _clean_text(api_base).rstrip("/")
    if base and not base.endswith("/v1") and "/v" not in base:
        return f"{base}/v1"
    return base


def _endpoint_for_model_type(api_base: str, model_type: str, endpoint_path: str = "") -> str:
    base = _base_with_optional_v1(api_base)
    path = endpoint_path or _MODEL_TYPE_ENDPOINT_PATHS.get(model_type, "/chat/completions")
    if not path.startswith("/"):
        path = f"/{path}"
    return f"{base}{path}" if base else ""


def _model_type_from_capabilities(model_type: Any, capabilities: Any) -> str:
    normalized = _normalize_provider(str(model_type or ""))
    if normalized in _MODEL_TYPE_ENDPOINT_PATHS:
        return normalized
    caps = {str(capability).strip().lower() for capability in capabilities or []}
    if "asr" in caps:
        return "asr"
    if "rerank" in caps:
        return "rerank"
    if "embedding" in caps:
        return "embedding"
    if "vision" in caps:
        return "vlm"
    return "llm"


def _canonical_provider_id(provider_id: Any) -> str:
    normalized = _normalize_provider(str(provider_id or "")).replace(" ", "-")
    aliases = {
        "siliconflow-asr": "siliconflow",
        "vision-default": "custom-vision-default",
        "embedding-default": "custom-embedding-default",
    }
    return aliases.get(normalized, normalized)


def _runtime_binding(rt: RuntimeSettings, key: str) -> dict[str, str]:
    bindings = rt.model_dump().get("runtime_model_bindings", {})
    if not isinstance(bindings, dict):
        return {}
    item = bindings.get(key)
    if isinstance(item, dict):
        return {
            "provider_id": _clean_text(item.get("provider_id")),
            "model_id": _clean_text(item.get("model_id")),
            "capability": _clean_text(item.get("capability")),
        }
    return {}


def _stage_runtime_binding(rt: RuntimeSettings, stage: str) -> dict[str, str]:
    normalized_stage = _normalize_stage(stage)
    item = _runtime_binding(rt, normalized_stage)
    if item:
        return item
    if normalized_stage == "polish":
        return _runtime_binding(rt, "subtitle_polish")
    return {}


def _provider_models(provider: dict[str, Any]) -> list[dict[str, Any]]:
    models = provider.get("models")
    if not isinstance(models, list):
        return []
    return [model for model in models if isinstance(model, dict)]


def _find_provider(rt: RuntimeSettings, provider_id: str) -> dict[str, Any] | None:
    requested = _canonical_provider_id(provider_id)
    providers = rt.model_dump().get("providers", [])
    if not isinstance(providers, list):
        return None
    for provider in providers:
        if isinstance(provider, dict) and _canonical_provider_id(provider.get("id")) == requested:
            return provider
    return None


def _find_provider_model(
    provider: dict[str, Any] | None,
    model_id: str = "",
    capability: str = "",
) -> dict[str, Any] | None:
    if provider is None:
        return None
    requested_model = _clean_text(model_id)
    requested_capability = _clean_text(capability).lower()
    for model in _provider_models(provider):
        if requested_model and _clean_text(model.get("model_id")) != requested_model:
            continue
        if requested_capability:
            caps = {str(value).strip().lower() for value in model.get("capabilities", [])}
            model_type = _clean_text(model.get("model_type")).lower()
            if requested_capability not in caps and requested_capability != model_type:
                continue
        return model
    return None


def resolve_provider_model_binding(
    rt: RuntimeSettings,
    provider_id: str,
    model_id: str = "",
    capability: str = "",
) -> ProviderModelBinding:
    """Resolve a provider/model inventory selection into endpoint details."""

    requested_provider = _canonical_provider_id(provider_id)
    provider = _find_provider(rt, requested_provider)
    if provider is None:
        return ProviderModelBinding(
            provider_id=requested_provider,
            provider_type="",
            model_id=_clean_text(model_id),
            model_type="llm",
            api_base="",
            api_key="",
            endpoint="",
            configured=False,
            enabled=False,
            reason="provider not found",
        )

    model = _find_provider_model(provider, model_id, capability)
    if model is None:
        return ProviderModelBinding(
            provider_id=requested_provider,
            provider_type=_clean_text(provider.get("provider_type")),
            model_id=_clean_text(model_id),
            model_type="llm",
            api_base=_base_with_optional_v1(_clean_text(provider.get("api_base"))),
            api_key=_openai_compatible_api_key(_clean_text(provider.get("api_key"))),
            endpoint="",
            configured=False,
            enabled=False,
            reason="provider model not found",
        )

    provider_type = _clean_text(provider.get("provider_type")).lower()
    model_type = _model_type_from_capabilities(model.get("model_type"), model.get("capabilities"))
    api_base = _base_with_optional_v1(_clean_text(provider.get("api_base")))
    api_key = _openai_compatible_api_key(_clean_text(provider.get("api_key")))
    endpoint = _endpoint_for_model_type(
        api_base,
        model_type,
        _clean_text(model.get("endpoint_path")),
    )
    enabled = bool(provider.get("enabled", True) and model.get("enabled", True))
    resolved_model = _clean_text(model.get("model_id"))
    cli_oauth = provider_type in {
        "codex_oauth",
        "agy_oauth",
        "kimi_oauth",
        "qoder_oauth",
    }
    configured = bool(enabled and resolved_model and (api_base or cli_oauth))
    return ProviderModelBinding(
        provider_id=requested_provider,
        provider_type=provider_type,
        model_id=resolved_model,
        model_type=model_type,
        api_base=api_base,
        api_key=api_key,
        endpoint=endpoint,
        configured=configured,
        enabled=enabled,
        reason="" if configured else "provider or model is disabled or incomplete",
        request_kwargs={
            "model": resolved_model,
            "api_kind": _MODEL_TYPE_API_KINDS.get(model_type, "chat"),
            "endpoint_path": _clean_text(model.get("endpoint_path"))
            or _MODEL_TYPE_ENDPOINT_PATHS.get(model_type, "/chat/completions"),
            "headers": (
                provider.get("headers") if isinstance(provider.get("headers"), dict) else {}
            ),
            "extra_body": (
                provider.get("extra_body")
                if isinstance(provider.get("extra_body"), dict)
                else {}
            ),
            "default_params": (
                model.get("default_params")
                if isinstance(model.get("default_params"), dict)
                else {}
            ),
            "cli_path": _clean_text(provider.get("cli_path")),
            "timeout_sec": provider.get("timeout_sec", 600),
            "cli_model_name": _clean_text(model.get("cli_model_name")),
        },
    )


def _llm_binding_from_provider(
    rt: RuntimeSettings,
    provider_id: str,
    model_id: str,
    stage: str,
) -> LLMBinding | None:
    provider_id = _canonical_provider_id(provider_id)
    if not provider_id or provider_id in {"local", "deepseek", "anthropic", "openai", "custom"}:
        return None
    binding = resolve_provider_model_binding(rt, provider_id, model_id, "llm")
    transport = {
        "codex_oauth": "codex_cli",
        "agy_oauth": "agy_cli",
        "kimi_oauth": "kimi_cli",
        "qoder_oauth": "qoder_cli",
    }.get(binding.provider_type, "litellm")
    if not binding.configured:
        return LLMBinding(
            provider=provider_id,
            stage=_normalize_stage(stage),
            transport=transport,
            model=binding.model_id,
            api_base=binding.api_base,
            api_key=binding.api_key,
            configured=False,
            reason=binding.reason,
            request_kwargs={},
        )
    normalized_stage = _normalize_stage(stage)
    if transport in {"codex_cli", "agy_cli", "kimi_cli", "qoder_cli"}:
        default_params = binding.request_kwargs.get("default_params")
        if not isinstance(default_params, dict):
            default_params = {}
        reasoning_effort = _clean_text(default_params.get("reasoning_effort"))
        if (
            normalized_stage == "polish"
            and binding.provider_type == "codex_oauth"
            and reasoning_effort.lower() in {"max", "xhigh", "high"}
        ):
            reasoning_effort = "low"
        return LLMBinding(
            provider=provider_id,
            stage=normalized_stage,
            transport=transport,
            model=_clean_text(binding.request_kwargs.get("cli_model_name")) or binding.model_id,
            configured=True,
            request_kwargs={
                "model": binding.model_id,
                "cli_path": binding.request_kwargs.get("cli_path", ""),
                "timeout_sec": binding.request_kwargs.get("timeout_sec", 600),
                "provider_type": binding.provider_type,
                "reasoning_effort": reasoning_effort,
            },
        )
    return LLMBinding(
        provider=provider_id,
        stage=_normalize_stage(stage),
        transport="litellm",
        model=f"openai/{binding.model_id}" if binding.model_id else "",
        api_base=binding.api_base,
        api_key=binding.api_key,
        configured=True,
        request_kwargs={
            "model": f"openai/{binding.model_id}",
            "api_key": binding.api_key,
            "api_base": binding.api_base,
            "custom_llm_provider": "openai",
            "num_retries": 3,
            **binding.request_kwargs.get("default_params", {}),
        },
    )


def resolve_service_model_binding(
    rt: RuntimeSettings,
    connection_id: str,
    model_id: str,
) -> ServiceModelBinding:
    """Resolve a typed service registry model into an API endpoint snapshot."""

    requested_connection = _clean_text(connection_id)
    requested_model = _clean_text(model_id)
    settings_data = rt.model_dump()
    connections = settings_data.get("service_connections", [])
    models = settings_data.get("service_models", [])

    connection = next(
        (
            item
            for item in connections
            if isinstance(item, dict) and _clean_text(item.get("id")) == requested_connection
        ),
        None,
    )
    model = next(
        (
            item
            for item in models
            if (
                isinstance(item, dict)
                and _clean_text(item.get("connection_id")) == requested_connection
                and _clean_text(item.get("model_id")) == requested_model
            )
        ),
        None,
    )

    if connection is None or model is None:
        missing = "connection" if connection is None else "model"
        return ServiceModelBinding(
            connection_id=requested_connection,
            model_id=requested_model,
            model_type="llm",
            api_base="",
            api_key="",
            endpoint="",
            configured=False,
            enabled=False,
            reason=f"service {missing} not found",
        )

    model_type = _model_type_from_capabilities(model.get("model_type"), model.get("capabilities"))
    api_base = _base_with_optional_v1(_clean_text(connection.get("api_base")))
    api_key = _openai_compatible_api_key(_clean_text(connection.get("api_key")))
    endpoint = _endpoint_for_model_type(
        api_base,
        model_type,
        _clean_text(model.get("endpoint_path")),
    )
    enabled = bool(connection.get("enabled", True) and model.get("enabled", True))
    configured = bool(enabled and api_base and requested_model)
    return ServiceModelBinding(
        connection_id=requested_connection,
        model_id=requested_model,
        model_type=model_type,
        api_base=api_base,
        api_key=api_key,
        endpoint=endpoint,
        configured=configured,
        enabled=enabled,
        reason="" if configured else "service connection or model is disabled or incomplete",
        request_kwargs={
            "model": requested_model,
            "api_kind": _MODEL_TYPE_API_KINDS.get(model_type, "chat"),
            "endpoint_path": _MODEL_TYPE_ENDPOINT_PATHS.get(model_type, "/chat/completions"),
            "default_params": (
                model.get("default_params")
                if isinstance(model.get("default_params"), dict)
                else {}
            ),
        },
    )


def resolve_asr_binding(
    rt: RuntimeSettings,
    task_options: dict[str, Any] | None = None,
    language: str | None = None,
) -> ASRBinding:
    """Resolve the ASR provider selected by task options and runtime settings."""

    options = task_options or {}
    diarization_enabled = (options.get("workflow") or {}).get("diarize", rt.enable_diarization)
    option_provider = _normalize_provider(options.get("asr_provider"))
    audio_flow = _normalize_provider(
        options.get("audio_processing_flow") or rt.audio_processing_flow
    )
    asr_runtime_binding = _runtime_binding(rt, "asr")
    if option_provider:
        provider = option_provider
        source = "task_option"
    elif bool(options.get("api_flow", False)):
        candidate = _canonical_provider_id(asr_runtime_binding.get("provider_id") or rt.asr_provider)
        provider = candidate if candidate and candidate not in LOCAL_ASR_PROVIDERS else "siliconflow"
        source = "api_flow"
    elif audio_flow == "moss":
        provider = "moss_cpp"
        source = "task_flow" if options.get("audio_processing_flow") else "audio_flow"
    elif asr_runtime_binding.get("provider_id"):
        provider = _canonical_provider_id(asr_runtime_binding.get("provider_id"))
        source = "runtime_binding"
    else:
        provider = _normalize_provider(rt.asr_provider)
        source = "settings"

    if provider not in ASR_PROVIDERS and not _find_provider_model(_find_provider(rt, provider), capability="asr"):
        supported = ", ".join(sorted(ASR_PROVIDERS))
        raise ValueError(f"Unsupported ASR provider '{provider}'. Supported providers: {supported}")

    num_speakers = options.get("num_speakers")
    if provider == "moss_cpp":
        from app.services.recognition.moss_cpp_asr import (
            resolve_moss_cpp_binary,
            resolve_moss_cpp_model,
        )

        binary_path = resolve_moss_cpp_binary(rt.moss_cpp_binary_path, required=False)
        model_path = resolve_moss_cpp_model(rt.moss_cpp_model_path, required=False)
        missing = []
        if not binary_path:
            missing.append("moss-transcribe.cpp binary")
        if not model_path:
            missing.append("MOSS GGUF model")
        return ASRBinding(
            provider="moss_cpp",
            source=source,
            model=model_path or rt.moss_cpp_model_path,
            language=language,
            diarize=True,
            num_speakers=num_speakers,
            configured=not missing,
            reason=f"Missing {', '.join(missing)}" if missing else "",
            request_kwargs={
                "binary_path": binary_path,
                "model_path": model_path,
                "device": rt.moss_cpp_device,
                "threads": rt.moss_cpp_threads,
                "max_new_tokens": rt.moss_cpp_max_new_tokens,
                "chunk_duration_sec": rt.moss_cpp_chunk_duration_sec,
                "chunk_overlap_sec": rt.moss_cpp_chunk_overlap_sec,
                "timeout_sec": rt.moss_cpp_timeout_sec,
            },
        )

    if provider == "llama_cpp":
        from app.services.recognition.llama_cpp_asr import validate_llama_asr_config

        bound_model = (
            _clean_text(asr_runtime_binding.get("model_id"))
            if asr_runtime_binding.get("provider_id") == provider else ""
        )
        model_path = _clean_text(options.get("asr_model")) or bound_model or rt.llama_asr_model_path
        chunk_strategy = _normalize_provider(options.get("asr_chunk_strategy") or rt.sherpa_chunk_strategy)
        config = {
            "binary_path": rt.llama_cpp_binary_path,
            "model_path": model_path,
            "mmproj_path": rt.llama_asr_mmproj_path,
            "device": rt.llama_asr_device,
            "parallel": rt.llama_asr_concurrency,
            "max_new_tokens": rt.llama_asr_max_new_tokens,
            "timeout_sec": rt.llama_asr_timeout_sec,
            "max_chunk_sec": rt.sherpa_max_chunk_sec,
            "vad_model_path": rt.sherpa_vad_model_path,
            "model_root": rt.sherpa_model_root,
            "chunk_strategy": chunk_strategy,
            "timestamp_mode": _clean_text(options.get("asr_timestamp_mode") or rt.asr_timestamp_mode).lower(),
            "aligner_model_path": rt.qwen3_aligner_model_path,
            "aligner_device": rt.aligner_device,
        }
        if draft := _clean_text(rt.llama_asr_dflash_model_path):
            config.update(
                binary_path=_clean_text(rt.llama_asr_dflash_binary_path),
                dflash_model_path=draft,
                ggml_backend_path=_clean_text(rt.llama_asr_dflash_backend_path),
            )
        reason = validate_llama_asr_config(config)
        return ASRBinding(
            provider=provider, source=source, model=model_path, language=language,
            diarize=bool(diarization_enabled and rt.pyannote_model_path and not options.get("disable_diarization", False)),
            num_speakers=num_speakers, chunk_strategy=chunk_strategy,
            configured=not reason, reason=reason, request_kwargs=config,
        )

    if provider == "sherpa_onnx":
        bound_model = _clean_text(asr_runtime_binding.get("model_id")) if asr_runtime_binding.get("provider_id") == provider else ""
        model_id = (
            _clean_text(options.get("asr_model"))
            or bound_model
            or rt.sherpa_model_id
            or _DEFAULT_SHERPA_MODEL
        )
        model_root = _clean_text(rt.sherpa_model_root)
        configured = True
        reason = ""
        try:
            from app.services.recognition.sherpa_catalog import resolve_model

            resolve_model(model_id, model_root)
        except (FileNotFoundError, RuntimeError, ValueError) as exc:
            configured = False
            reason = str(exc)
        chunk_strategy = _normalize_provider(
            options.get("asr_chunk_strategy") or rt.sherpa_chunk_strategy
        )
        diarize = bool(
            diarization_enabled
            and rt.pyannote_model_path
            and not options.get("disable_diarization", False)
        )
        return ASRBinding(
            provider="sherpa_onnx",
            source=source,
            model=model_id,
            language=language,
            diarize=diarize,
            num_speakers=num_speakers,
            chunk_strategy=chunk_strategy,
            configured=configured,
            reason=reason,
            request_kwargs={
                "model_id": model_id,
                "model_root": model_root,
                "device": rt.sherpa_device,
                "num_threads": rt.sherpa_num_threads,
                "debug": rt.sherpa_debug,
                "chunk_strategy": chunk_strategy,
                "max_chunk_sec": rt.sherpa_max_chunk_sec,
                "vad_model_path": rt.sherpa_vad_model_path,
                "timestamp_mode": _clean_text(
                    options.get("asr_timestamp_mode") or rt.asr_timestamp_mode
                ).lower(),
                "aligner_model_path": rt.qwen3_aligner_model_path,
                "aligner_device": rt.aligner_device,
                "diarize": diarize,
                "num_speakers": num_speakers,
            },
        )

    # The selected endpoint, key and model travel together. Never borrow the
    # active provider's key or model for an explicitly selected different one.
    same_provider = _canonical_provider_id(asr_runtime_binding.get("provider_id")) == provider
    bound_model = asr_runtime_binding.get("model_id") if same_provider else ""
    model = _clean_text(options.get("asr_model") or bound_model or getattr(rt, f"{provider}_asr_model", ""))
    record = _find_provider(rt, provider)
    defaults = {}
    reason = ""
    if record is not None:
        selected = resolve_provider_model_binding(rt, provider, model, "asr")
        api_base = selected.api_base
        api_key = _clean_text(record.get("api_key"))
        endpoint = selected.endpoint
        model = selected.model_id
        defaults = selected.request_kwargs.get("default_params", {})
        if not selected.configured or selected.model_type != "asr":
            reason = selected.reason or "the selected model does not support audio transcription"
    else:
        api_base = _base_with_optional_v1(getattr(rt, f"{provider}_api_base", ""))
        api_key = _clean_text(getattr(rt, f"{provider}_api_key", ""))
        endpoint = _endpoint_for_model_type(api_base, "asr")
    if provider in (rt.deleted_provider_ids or []):
        reason = "ASR provider was removed"
    if not api_base or not endpoint or not model or (provider in {"groq", "siliconflow"} and not api_key):
        reason = reason or f"{provider} 缺少 API 地址、密钥或语音识别模型"
    lang_hint = language or getattr(rt, f"{provider}_asr_language", "") or None
    strategy = _normalize_provider(
        options.get("asr_chunk_strategy") or getattr(rt, f"{provider}_asr_chunk_strategy", "ffmpeg")
    )
    timing = {}
    if provider == "siliconflow":
        # A local recognizer's alignment preference must not pull a GPU model
        # into the API-only workflow. Hybrid alignment is an explicit choice.
        mode = _clean_text(
            options.get("asr_timestamp_mode") or rt.siliconflow_asr_timestamp_mode
        ).lower()
        if options.get("api_flow"):
            mode = "auto"
            strategy = "ffmpeg"
        elif mode == "vad":
            strategy = "vad"
        timing["timestamp_mode"] = mode
        if mode == "qwen_forced":
            timing.update(
                aligner_model_path=rt.qwen3_aligner_model_path, aligner_device=rt.aligner_device
            )
            if not rt.qwen3_aligner_model_path:
                reason = reason or "请配置 Qwen3 ForcedAligner 模型目录，或选择接口时间戳"
    diarize = bool(
        diarization_enabled and rt.pyannote_model_path
        and not options.get("disable_diarization", False) and not options.get("api_flow", False)
    )
    return ASRBinding(
        provider=provider, source=source, model=model, api_base=api_base, api_key=api_key,
        language=lang_hint, diarize=diarize, num_speakers=num_speakers, chunk_strategy=strategy,
        configured=not reason, reason=reason,
        request_kwargs={
            "endpoint": endpoint,
            "model": model,
            "language": lang_hint,
            "max_chunk_sec": getattr(rt, f"{provider}_asr_max_chunk_sec", 30),
            "timeout_sec": getattr(rt, f"{provider}_asr_timeout_sec", 120),
            "chunk_strategy": strategy,
            "diarize": diarize,
            "num_speakers": num_speakers,
            "default_params": defaults,
            **timing,
        },
    )


def resolve_vlm_binding(rt: RuntimeSettings) -> EndpointBinding:
    """Resolve the image-understanding model endpoint."""

    vision_binding = _runtime_binding(rt, "vision")
    if _canonical_provider_id(vision_binding.get("provider_id")) == "local":
        engine = _clean_text(rt.local_llm_engine).lower() or "transformers"
        model_path = _clean_text(rt.local_llm_model_path)
        mmproj_path = _clean_text(rt.local_llm_mmproj_path)
        model = (
            _clean_text(vision_binding.get("model_id"))
            or _clean_text(rt.local_llm_name)
            or "Local LLM"
        )
        configured = bool(engine == "llama_cpp" and model_path and mmproj_path)
        reason = "" if configured else (
            "local vision requires llama_cpp, local_llm_model_path, and local_llm_mmproj_path"
        )
        return EndpointBinding(
            capability="vlm",
            model=model,
            api_base="local://llama_cpp" if configured else "",
            api_key="local",
            configured=configured,
            enabled=configured,
            reason=reason,
            request_kwargs={
                "local_engine": engine,
                "binary_path": _clean_text(rt.llama_cpp_binary_path),
                "model_path": model_path,
                "mmproj_path": mmproj_path,
                "alias": model,
                "device": rt.local_llm_device,
                "ctx": rt.local_llm_n_ctx,
                "n_batch": rt.local_llm_n_batch,
                "kv_unified": True,
                "n_gpu_layers": rt.local_llm_n_gpu_layers,
                "parallel": rt.local_llm_concurrency,
                "max_tokens": rt.vlm_max_tokens,
                "concurrency": rt.local_llm_concurrency,
                "timeout_sec": rt.local_llm_timeout_sec,
                "startup_timeout_sec": rt.local_llm_timeout_sec,
                "keepalive_sec": rt.local_llm_keepalive_sec,
            },
        )
    if vision_binding.get("provider_id"):
        provider_binding = resolve_provider_model_binding(
            rt,
            vision_binding["provider_id"],
            vision_binding.get("model_id", ""),
            "vision",
        )
        if provider_binding.configured or provider_binding.reason != "provider not found":
            oauth_cli = provider_binding.provider_type in {
                "codex_oauth",
                "agy_oauth",
                "kimi_oauth",
                "qoder_oauth",
            }
            cli_model_name = _clean_text(
                provider_binding.request_kwargs.get("cli_model_name")
            )
            return EndpointBinding(
                capability="vlm",
                model=(cli_model_name or provider_binding.model_id),
                api_base=provider_binding.api_base,
                api_key=provider_binding.api_key,
                configured=provider_binding.configured,
                enabled=provider_binding.enabled,
                reason=provider_binding.reason,
                request_kwargs={
                    "max_tokens": rt.vlm_max_tokens,
                    "concurrency": rt.vlm_concurrency,
                    "timeout_sec": (
                        max(float(rt.vlm_timeout_sec), float(provider_binding.request_kwargs.get("timeout_sec") or 0))
                        if oauth_cli
                        else rt.vlm_timeout_sec
                    ),
                    "transport": "oauth_cli" if oauth_cli else "openai_compatible",
                    "provider_id": provider_binding.provider_id,
                    "provider_type": provider_binding.provider_type,
                    "cli_path": provider_binding.request_kwargs.get("cli_path", ""),
                    "model_id": provider_binding.model_id,
                    "reasoning_effort": _clean_text(
                        provider_binding.request_kwargs.get("default_params", {}).get(
                            "reasoning_effort"
                        )
                    ),
                    **provider_binding.request_kwargs.get("default_params", {}),
                },
            )

    explicit_api_base = _clean_text(rt.vlm_api_base)
    explicit_model = _clean_text(rt.vlm_model)
    if explicit_api_base:
        api_base = _base_with_optional_v1(explicit_api_base)
        model = explicit_model
        api_key = _openai_compatible_api_key(_clean_text(rt.vlm_api_key))
        configured = bool(api_base and model)
        reason = "" if configured else "vlm_api_base or vlm_model is empty"
    else:
        api_base = _normalize_siliconflow_base(rt.siliconflow_api_base)
        model = explicit_model or _DEFAULT_SILICONFLOW_VLM_MODEL
        if model.lower() in _LEGACY_VLM_DEFAULT_MODELS:
            model = _DEFAULT_SILICONFLOW_VLM_MODEL
        api_key = _clean_text(rt.vlm_api_key) or _clean_text(rt.siliconflow_api_key)
        configured = bool(api_base and api_key and model)
        reason = "" if configured else "siliconflow api_base, api_key, or vlm_model is empty"

    return EndpointBinding(
        capability="vlm",
        model=model,
        api_base=api_base,
        api_key=api_key,
        configured=configured,
        enabled=configured,
        reason=reason,
        request_kwargs={
            "max_tokens": rt.vlm_max_tokens,
            "concurrency": rt.vlm_concurrency,
            "timeout_sec": rt.vlm_timeout_sec,
        },
    )


def resolve_embedding_binding(rt: RuntimeSettings) -> EndpointBinding:
    """Resolve the knowledge-base embedding endpoint."""

    enabled = bool(rt.kb_enabled)
    embedding_binding = _runtime_binding(rt, "embedding")
    if enabled and embedding_binding.get("provider_id"):
        provider_binding = resolve_provider_model_binding(
            rt,
            embedding_binding["provider_id"],
            embedding_binding.get("model_id", ""),
            "embedding",
        )
        if provider_binding.configured or provider_binding.reason != "provider not found":
            return EndpointBinding(
                capability="embedding",
                model=provider_binding.model_id,
                api_base=provider_binding.api_base,
                api_key=provider_binding.api_key,
                configured=provider_binding.configured,
                enabled=provider_binding.enabled,
                reason=provider_binding.reason,
                request_kwargs={
                    "dimension": rt.kb_embedding_dim,
                    "chunk_size_chars": rt.kb_chunk_size_chars,
                    "chunk_overlap_chars": rt.kb_chunk_overlap_chars,
                    **provider_binding.request_kwargs.get("default_params", {}),
                },
            )

    configured = bool(enabled and rt.kb_embedding_api_base and rt.kb_embedding_model)
    if not enabled:
        reason = "kb_enabled is false"
    elif not configured:
        reason = "kb_embedding_api_base or kb_embedding_model is empty"
    else:
        reason = ""
    return EndpointBinding(
        capability="embedding",
        model=rt.kb_embedding_model,
        api_base=rt.kb_embedding_api_base,
        api_key=_openai_compatible_api_key(rt.kb_embedding_api_key),
        configured=configured,
        enabled=enabled,
        reason=reason,
        request_kwargs={
            "dimension": rt.kb_embedding_dim,
            "chunk_size_chars": rt.kb_chunk_size_chars,
            "chunk_overlap_chars": rt.kb_chunk_overlap_chars,
        },
    )


def _analysis_stage_bindings(
    rt: RuntimeSettings,
    provider_override: str = "",
) -> dict[str, LLMBinding]:
    return {
        "analyze": resolve_llm_binding(rt, provider_override=provider_override, stage="analyze"),
        "summary": resolve_llm_binding(rt, provider_override=provider_override, stage="summary"),
        "mindmap": resolve_llm_binding(rt, provider_override=provider_override, stage="mindmap"),
        "detail": resolve_llm_binding(rt, provider_override=provider_override, stage="summary"),
    }


def resolve_pipeline_model_bindings(
    rt: RuntimeSettings,
    *,
    task_options: dict[str, Any] | None = None,
    content_subtype: str | None = None,
    has_platform_subtitle: bool = False,
    has_images: bool = False,
) -> PipelineModelBindings:
    """Resolve the model bindings implied by the pipeline branch.

    The function mirrors the model-facing branch choices in core.pipeline:
    note tasks skip audio work, subtitle tasks skip ASR, and normal media tasks
    select ASR from task options/runtime settings.
    """

    options = task_options or {}
    subtype = _clean_text(content_subtype).lower()
    vlm = resolve_vlm_binding(rt)
    embedding = resolve_embedding_binding(rt)
    run_kb_index = embedding.configured

    if subtype in {"image_note", "text_note"}:
        run_vlm = subtype == "image_note" and has_images and vlm.configured
        note_llm_provider = (
            "deepseek" if resolve_deepseek_llm_binding(rt, "summary").configured else ""
        )
        return PipelineModelBindings(
            branch=subtype,
            transcript_source="note",
            run_separation=False,
            run_asr=False,
            run_subtitle_processor=False,
            run_polish=False,
            run_analysis=True,
            run_vlm=run_vlm,
            run_kb_index=run_kb_index,
            llm_stages=_analysis_stage_bindings(rt, provider_override=note_llm_provider),
            vlm=vlm,
            embedding=embedding,
            notes={
                "content_subtype": subtype,
                "has_images": bool(has_images),
                "llm_provider_override": note_llm_provider,
            },
        )

    use_platform_subtitle = bool(has_platform_subtitle and not options.get("force_asr", False))
    if use_platform_subtitle:
        return PipelineModelBindings(
            branch="subtitle",
            transcript_source="platform",
            run_separation=False,
            run_asr=False,
            run_subtitle_processor=True,
            run_polish=True,
            run_analysis=True,
            run_vlm=False,
            run_kb_index=run_kb_index,
            polish=resolve_llm_binding(rt, stage="polish"),
            llm_stages=_analysis_stage_bindings(rt),
            vlm=vlm,
            embedding=embedding,
            notes={"has_platform_subtitle": True},
        )

    skip_separation = bool(options.get("skip_separation", False))
    api_flow = bool(options.get("api_flow", False))
    asr = resolve_asr_binding(rt, options)
    run_separation = not (skip_separation or api_flow)
    return PipelineModelBindings(
        branch="asr",
        transcript_source="asr",
        run_separation=run_separation,
        run_asr=True,
        run_subtitle_processor=False,
        run_polish=True,
        run_analysis=True,
        run_vlm=False,
        run_kb_index=run_kb_index,
        asr=asr,
        polish=resolve_polish_llm_binding(rt),
        llm_stages=_analysis_stage_bindings(rt),
        vlm=vlm,
        embedding=embedding,
        notes={
            "skip_separation": skip_separation,
            "api_flow": api_flow,
            "force_asr": bool(options.get("force_asr", False)),
        },
    )
