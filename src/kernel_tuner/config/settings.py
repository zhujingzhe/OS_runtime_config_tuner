import os
import json
from pathlib import Path
from typing import Optional, Dict, Any
from dataclasses import dataclass


@dataclass
class LLMSettings:
    api_key: str
    base_url: str
    model_name: str
    temperature: float = 0.0


@dataclass
class ProjectSettings:
    project_root: Path
    data_dir: Path
    experiments_dir: Path

    # LLM Configuration
    llm: LLMSettings

    # Generic config storage
    extra_config: Dict[str, Any]


class SettingsManager:
    _instance: Optional[ProjectSettings] = None

    @classmethod
    def load_from_env(cls, env_path: Optional[str] = None) -> ProjectSettings:
        """
        Load configuration from Environment Variables and .env file.
        .env file takes precedence over defaults, but Environment Variables take precedence over .env file.
        """
        # Determine paths
        # Assuming this file is in src/kernel_tuner/config/settings.py
        # Root is 3 levels up: src/kernel_tuner/config -> src/kernel_tuner -> src -> root
        current_file = Path(__file__).resolve()
        project_root = current_file.parents[3]

        if env_path:
            env_file = Path(env_path)
        else:
            env_file = project_root / ".env"

        # Load .env file manually to avoid external dependency if possible
        file_env_vars = {}
        if env_file.exists():
            with open(env_file, "r") as f:
                for line in f:
                    line = line.strip()
                    if not line or line.startswith("#"):
                        continue
                    if "=" in line:
                        key, val = line.split("=", 1)
                        file_env_vars[key.strip()] = val.strip().strip('"').strip("'")

        def get_var(key: str, default: Any = None) -> str:
            return os.environ.get(key, file_env_vars.get(key, default))

        # Build paths
        data_dir = project_root / get_var("DATA_DIR", "data")
        experiments_dir = project_root / get_var("EXPERIMENTS_DIR", "experiments")

        # Build LLM Settings
        llm_settings = LLMSettings(
            api_key=get_var("LLM_API_KEY", ""),
            base_url=get_var("LLM_BASE_URL", "https://api.openai.com/v1"),
            model_name=get_var("LLM_MODEL", "gemini-3-pro-preview"),
            temperature=float(get_var("LLM_TEMPERATURE", "0.0")),
        )

        # Load any extra json config if specified
        extra_config = {}
        extra_config_path = get_var("CONFIG_FILE")
        if extra_config_path and Path(extra_config_path).exists():
            try:
                with open(extra_config_path, "r") as f:
                    extra_config = json.load(f)
            except Exception as e:
                print(f"Warning: Failed to load config file {extra_config_path}: {e}")

        cls._instance = ProjectSettings(
            project_root=project_root,
            data_dir=data_dir,
            experiments_dir=experiments_dir,
            llm=llm_settings,
            extra_config=extra_config,
        )
        return cls._instance

    @classmethod
    def get_settings(cls) -> ProjectSettings:
        if cls._instance is None:
            return cls.load_from_env()
        return cls._instance


# Global instance for easy import
settings = SettingsManager.get_settings()
