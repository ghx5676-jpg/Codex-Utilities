"""应用配置与用户数据目录。"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

APP_NAME = "PaddleOCR_PDF_Markdown"


def get_app_data_dir() -> Path:
    """返回当前用户有权限写入的应用数据目录。"""
    if os.name == "nt":
        base = Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData" / "Local"))
    elif os.sys.platform == "darwin":
        base = Path.home() / "Library" / "Application Support"
    else:
        base = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config"))
    path = base / APP_NAME
    path.mkdir(parents=True, exist_ok=True)
    return path


APP_DATA_DIR = get_app_data_dir()
CONFIG_FILE = APP_DATA_DIR / "config.json"
LOG_FILE = APP_DATA_DIR / "app.log"

VL_MODELS = ("PaddleOCR-VL-1.8", "PaddleOCR-VL-1.6")
MODELS = (*VL_MODELS, "PP-StructureV3")

DEFAULT_CONFIG: dict[str, Any] = {
    "output_dir": str(Path.home() / "Documents" / "PaddleOCR_Markdown"),
    "model": VL_MODELS[0],
    "prettify_markdown": True,
    "use_chart_recognition": True,
    "download_images": True,
    "overwrite": False,
}


def load_config() -> dict[str, Any]:
    """读取配置；文件损坏或字段类型不正确时回退到安全默认值。"""
    config = DEFAULT_CONFIG.copy()
    try:
        raw = json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return config
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return config

    if not isinstance(raw, dict):
        return config

    for key, default_value in DEFAULT_CONFIG.items():
        value = raw.get(key, default_value)
        if isinstance(value, type(default_value)):
            config[key] = value
    if config["model"] not in MODELS:
        config["model"] = DEFAULT_CONFIG["model"]
    return config


def save_config(config: dict[str, Any]) -> None:
    """原子保存非敏感配置；不保存 API Token。"""
    data = {key: config.get(key, value) for key, value in DEFAULT_CONFIG.items()}
    temp_path = CONFIG_FILE.with_suffix(".tmp")
    try:
        temp_path.write_text(
            json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        temp_path.replace(CONFIG_FILE)
    except OSError:
        try:
            temp_path.unlink(missing_ok=True)
        except OSError:
            pass
        raise
