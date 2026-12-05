from functools import lru_cache
from pathlib import Path

from pydantic import BaseModel, Field
from pydantic_settings import BaseSettings, SettingsConfigDict

from app.core.user_paths import default_data_root
from app.version import __version__


class LLMProviderConfig(BaseModel):
    """单个 LLM Provider 配置"""
    name: str  # 显示名称
    api_base: str = ""  # API Base URL (留空使用官方默认)
    api_key: str = ""
    model: str = ""  # 默认模型
    enabled: bool = True


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # API Settings
    api_title: str = "Media Process Pipeline"
    api_version: str = __version__
    debug: bool = False

    # CORS
    cors_origins: list[str] = [
        "http://localhost:5173",
        "http://127.0.0.1:5173",
        "http://127.0.0.1:18000",
        "capacitor://localhost",
        "http://localhost",
        "https://localhost",
    ]

    # Persistent library stays independent of the source checkout.
    data_root: Path = Field(default_factory=default_data_root)

    # =========================================================================
    # LLM Configuration (使用 LiteLLM 统一处理)
    # =========================================================================
    # 当前使用的 provider (对应 llm_providers 的 key)
    llm_provider: str = "anthropic"

    # 内置 provider 配置 (可通过环境变量覆盖)
    anthropic_api_key: str = ""
    anthropic_api_base: str = ""  # 留空使用官方
    anthropic_model: str = "claude-sonnet-4-20250514"

    openai_api_key: str = ""
    openai_api_base: str = ""  # 留空使用官方
    openai_model: str = "gpt-4o"

    # 自定义 OpenAI Compatible provider
    custom_api_key: str = ""
    custom_api_base: str = ""  # 例如: http://localhost:11434/v1
    custom_model: str = ""  # 例如: llama3, qwen2
    custom_name: str = "Custom"  # 显示名称

    # LiteLLM 通用设置
    temperature: float = 0.1

    # =========================================================================
    # Diarization settings
    # =========================================================================
    hf_token: str = ""
    pyannote_model_path: str = ""
    pyannote_segmentation_path: str = ""

    # =========================================================================
    # UVR settings
    # =========================================================================
    uvr_model: str = "UVR-MDX-NET-Inst_HQ_3"
    uvr_model_dir: str = ""
    uvr_mdx_inst_hq3_path: str = ""
    uvr_hp_uvr_path: str = ""
    uvr_denoise_lite_path: str = ""
    uvr_kim_vocal_2_path: str = ""
    uvr_deecho_dereverb_path: str = ""
    uvr_htdemucs_path: str = ""
    uvr_chunk_duration_sec: float = 300.0

    # =========================================================================
    # Other settings
    # =========================================================================
    bilibili_sessdata: str = ""

    def get_llm_config(self, provider: str | None = None) -> dict:
        """获取指定 provider 的 LLM 配置（OpenAI-compatible 格式）。"""
        provider = provider or self.llm_provider

        if provider == "anthropic":
            config = {
                "model": self.anthropic_model,
                "api_key": self.anthropic_api_key,
                "base_url": self.anthropic_api_base or "https://api.anthropic.com/v1",
            }
        elif provider == "openai":
            config = {
                "model": self.openai_model,
                "api_key": self.openai_api_key,
            }
            if self.openai_api_base:
                config["base_url"] = self.openai_api_base
        elif provider == "custom":
            config = {
                "model": self.custom_model,
                "api_key": self.custom_api_key or "not-needed",
                "base_url": self.custom_api_base,
            }
        else:
            raise ValueError(f"Unknown LLM provider: {provider}")

        config["temperature"] = self.temperature
        return config


@lru_cache
def get_settings() -> Settings:
    return Settings()
