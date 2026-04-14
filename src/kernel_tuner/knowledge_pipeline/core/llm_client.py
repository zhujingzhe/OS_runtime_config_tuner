import os
import re
import yaml
from openai import OpenAI
from pathlib import Path
from typing import Dict, Any, Optional

class LLMClient:
    def __init__(self, model_name: str):
        self.model_name = model_name
        self.config = self._load_config(model_name)
        self.client = self._init_client()

    def _load_config(self, model_name: str) -> Dict[str, Any]:
        # 定位配置文件路径: 当前文件所在目录 -> 上一级 -> config -> model_registry.yaml
        current_dir = Path(__file__).resolve().parent
        config_path = current_dir.parent / "config" / "model_registry.yaml"
        
        if not config_path.exists():
            raise FileNotFoundError(f"Model registry config not found at: {config_path}")
            
        with open(config_path, 'r', encoding='utf-8') as f:
            registry = yaml.safe_load(f)
            
        if not registry or "models" not in registry:
             raise ValueError("Invalid registry config format.")

        if model_name not in registry["models"]:
            raise ValueError(f"Model '{model_name}' not defined in registry.")
            
        return registry["models"][model_name]

    def _init_client(self) -> OpenAI:
        base_url = self.config.get("base_url")
        api_key_val = self.config.get("api_key")
        
        # 如果配置是 online_api 且指定了 env_key_name，则尝试从环境变量读取
        if self.config.get("type") == "online_api" and self.config.get("env_key_name"):
            env_key_name = self.config.get("env_key_name")
            api_key_val = os.getenv(env_key_name)
            if not api_key_val:
                raise ValueError(f"Environment variable '{env_key_name}' is not set.")
        
        # 如果是 vLLM 本地部署，通常 key 为 "EMPTY"
        if api_key_val is None:
             api_key_val = "EMPTY"

        return OpenAI(base_url=base_url, api_key=api_key_val)

    def chat(
        self,
        messages,
        temperature: float = 0.1,
        max_tokens: int = 4096,
        force_json: bool = False,
    ) -> Optional[str]:
        """
        统一的对话接口
        """
        try:
            create_kwargs: Dict[str, Any] = {
                "model": self.model_name,
                "messages": messages,
                "temperature": temperature,
                "max_tokens": max_tokens,
            }

            # Best-effort JSON mode (supported by OpenAI and some compatible providers).
            # If provider rejects this field, we'll fall back automatically.
            if force_json:
                create_kwargs["response_format"] = {"type": "json_object"}

            response = self.client.chat.completions.create(**create_kwargs)
            return response.choices[0].message.content
        except Exception as e:
            error_text = str(e)

            # If provider doesn't support response_format/json mode, retry once without it.
            if force_json and (
                "response_format" in error_text
                or "Unknown field" in error_text
                or "unexpected keyword" in error_text
                or "Unrecognized request argument" in error_text
            ):
                try:
                    response = self.client.chat.completions.create(
                        model=self.model_name,
                        messages=messages,
                        temperature=temperature,
                        max_tokens=max_tokens,
                    )
                    return response.choices[0].message.content
                except Exception as retry_error:
                    print(f"[LLM Error] Fallback without response_format failed: {retry_error}")

            # Retry once with a smaller max_tokens if provider reports token overflow for completion budget.
            match = re.search(r"\((\d+)\s*>\s*(\d+)\s*-\s*(\d+)\)", error_text)
            if match:
                model_ctx = int(match.group(2))
                input_tokens = int(match.group(3))
                available_completion = model_ctx - input_tokens
                safe_max_tokens = max(128, min(1024, available_completion - 128))

                if safe_max_tokens < max_tokens and available_completion > 0:
                    try:
                        print(
                            f"[LLM Warn] max_tokens={max_tokens} too large for current prompt; "
                            f"retrying with max_tokens={safe_max_tokens}."
                        )
                        response = self.client.chat.completions.create(
                            model=self.model_name,
                            messages=messages,
                            temperature=temperature,
                            max_tokens=safe_max_tokens
                        )
                        return response.choices[0].message.content
                    except Exception as retry_error:
                        print(f"[LLM Error] Retry failed: {retry_error}")

            print(f"[LLM Error] Request failed: {e}")
            # 这里可以添加重试逻辑
            return None
