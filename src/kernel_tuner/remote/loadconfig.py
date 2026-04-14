from __future__ import annotations

import json
import os
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class RemoteSettings:
    host: str
    port: int
    username: str
    password: str
    remote_kernel_dir: str | None = None
    key_filename: str | None = None
    connect_timeout: float | None = None


def default_remote_config_path() -> str:
    # 路径：runtime_config/src/kernel_tuner/remote/remote_config.json
    current_file = Path(__file__).resolve()
    # 当前文件 loadconfig.py 就在 remote 目录下，所以直接找同级的 remote_config.json 即可
    return str(current_file.parent / "remote_config.json")


def load_remote_config(config_path: str | None = None) -> dict:
    """加载远程配置。

    优先级：
    1) 显式传入 config_path
    2) 环境变量 AUTO_OS_REMOTE_CONFIG
    3) repo 默认 workflow/remote_config.json

    返回 dict；不存在则返回空 dict。
    """
    if config_path:
        cfg_path = config_path
    elif os.environ.get("AUTO_OS_REMOTE_CONFIG"):
        cfg_path = os.environ.get("AUTO_OS_REMOTE_CONFIG")
    else:
        cfg_path = default_remote_config_path()

    if not cfg_path or not os.path.exists(cfg_path):
        # 尝试打印一下路径协助调试
        print(f"[Warning] Remote config not found at: {cfg_path}")
        return {}

    with open(cfg_path, "r", encoding="utf-8") as f:
        return json.load(f)

def resolve_remote_settings(cfg: dict) -> RemoteSettings:
    """从 remote_config.json 内容 解析出 RemoteSettings 对象。"""
    # 兼容结构：有些人直接把 ssh 放在根下 {"host":...}，有些人放在 {"ssh": {"host":...}}
    # 优先取 ssh 字段
    if "ssh" in cfg:
        ssh_cfg = cfg["ssh"]
    else:
        # 尝试直接取，如果含 host 字段
        ssh_cfg = cfg

    paths_cfg = cfg.get("paths", {})

    host = ssh_cfg.get("host")
    port = int(ssh_cfg.get("port", 22))
    username = ssh_cfg.get("username")
    password = ssh_cfg.get("password")
    key_filename = ssh_cfg.get("key_filename")
    connect_timeout = ssh_cfg.get("connect_timeout")
    
    # 远程目录可能在 ssh 里也可能在 paths 里
    remote_kernel_dir = paths_cfg.get("remote_kernel_dir") or ssh_cfg.get("remote_kernel_dir")

    required_fields = []
    if not host: required_fields.append("host")
    if not username: required_fields.append("username")

    if required_fields:
        # 如果还没找到，可能就是配置加载失败了
        raise ValueError("remote_config.json 缺少必要字段: " + ", ".join(required_fields))
        
    # 如果没有 key 也没有 password，警告一下但允许尝试（可能是 agent auth）
    # if not key_filename and not password:
    #    print("Warning: No password or key_filename provided.")

    return RemoteSettings(
        host=str(host),
        port=port,
        username=str(username),
        password=str(password) if password else None,
        remote_kernel_dir=str(remote_kernel_dir) if remote_kernel_dir else None,
        key_filename=str(key_filename) if key_filename else None,
        connect_timeout=(
            float(connect_timeout)
            if isinstance(connect_timeout, (int, float))
            else None
        ),
    )
