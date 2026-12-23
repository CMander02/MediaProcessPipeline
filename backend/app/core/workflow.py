"""Optional media stages. Transcript acquisition and saving are always required."""

from typing import Literal

from pydantic import BaseModel, ConfigDict, StrictBool, TypeAdapter


_RETENTION = TypeAdapter(Literal["original", "audio", "text"])
SINGLE_OUTPUTS = {"summary": "摘要", "mindmap": "思维导图", "detail": "详情"}


class WorkflowConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    source_analysis: StrictBool = True
    visual_speaker_count: StrictBool = False
    transcript_context: StrictBool = True
    reference_links: StrictBool = False
    separate: StrictBool = True
    diarize: StrictBool = True
    speaker_review: StrictBool = True
    polish: StrictBool = True
    analyze: StrictBool = True
    summary: StrictBool = True
    mindmap: StrictBool = True
    detail: StrictBool = True


def snapshot_workflow(options: dict, settings) -> dict:
    """Merge task overrides once; unconfigured old clients retain subtitle-first behavior."""
    if "retain_media" in options:
        _RETENTION.validate_python(options["retain_media"])
    defaults = getattr(settings, "pipeline_workflow", None)
    override = options.get("workflow")
    text_only = getattr(settings, "subtitle_text_only", False)
    if defaults is None and override is None:
        result = dict(options)
        if text_only:
            result.setdefault("subtitle_text_only", True)
        return result
    base = defaults.model_dump() if isinstance(defaults, WorkflowConfig) else dict(defaults or {})
    if override is not None:
        base.update(WorkflowConfig.model_validate(override).model_dump(exclude_unset=True))
    workflow = WorkflowConfig.model_validate(base)
    return {
        **options,
        "workflow": workflow.model_dump(),
        "force_asr": bool(options.get("force_asr", settings.force_asr)),
        "subtitle_text_only": bool(options.get("subtitle_text_only", text_only)),
    }


def stage_enabled(task, stage: str) -> bool:
    default = stage not in {"visual_speaker_count", "reference_links"}
    return bool((task.options.get("workflow") or {}).get(stage, default))


def step_skipped(task, step: str) -> bool:
    if step == "analyze":
        return not any(stage_enabled(task, stage) for stage in ("analyze", "summary", "mindmap", "detail"))
    if step in {"separate", "speaker_review", "polish"}:
        return not stage_enabled(task, step)
    return False
