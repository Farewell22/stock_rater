# -*- coding: utf-8 -*-
"""
YAML 配置文件管理器

支持：读取、保存（自动备份）、保存为默认、恢复默认、列出备份历史
"""
from __future__ import annotations

import shutil
from datetime import datetime
from pathlib import Path
from typing import Any

import yaml

_PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
_CONFIG_DIR = _PROJECT_ROOT / "config"
_BACKUP_DIR = _CONFIG_DIR / "backups"

CONFIG_FILES: dict[str, Path] = {
    "fetch_kline": _CONFIG_DIR / "fetch_kline.yaml",
    "stock_rater": _CONFIG_DIR / "stock_rater.yaml",
    "stock_monitor": _CONFIG_DIR / "stock_monitor.yaml",
    "weekly_invest": _CONFIG_DIR / "weekly_invest.yaml",
    "position_helper": _CONFIG_DIR / "position_helper.yaml",
    "brick_rater": _CONFIG_DIR / "brick_rater.yaml",
    "market_cloud": _CONFIG_DIR / "market_cloud.yaml",
    "ai_analyst": _CONFIG_DIR / "ai_analyst.yaml",
    "llm": _CONFIG_DIR / "llm.yaml",
    "personas": _CONFIG_DIR / "personas.yaml",
}


def _ensure_backup_dir() -> None:
    _BACKUP_DIR.mkdir(parents=True, exist_ok=True)


def load_config(name: str) -> dict[str, Any]:
    """按名称加载 YAML 配置文件"""
    path = CONFIG_FILES.get(name)
    if path is None:
        raise ValueError(f"未知配置名称: {name}")
    if not path.exists():
        return {}
    with open(path, "r", encoding="utf-8") as f:
        return yaml.safe_load(f) or {}


def save_config(name: str, data: dict[str, Any]) -> Path:
    """保存配置，自动创建时间戳备份。返回备份路径"""
    path = CONFIG_FILES[name]
    _ensure_backup_dir()

    # 先备份当前文件
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    backup_path = _BACKUP_DIR / f"{name}_{ts}.yaml"
    if path.exists():
        shutil.copy2(path, backup_path)

    # 写入新配置
    with open(path, "w", encoding="utf-8") as f:
        yaml.dump(data, f, allow_unicode=True, default_flow_style=False, sort_keys=False)

    return backup_path


def save_as_default(name: str) -> Path:
    """将当前配置保存为默认快照"""
    path = CONFIG_FILES[name]
    _ensure_backup_dir()
    default_path = _BACKUP_DIR / f"{name}_default.yaml"
    if path.exists():
        shutil.copy2(path, default_path)
    return default_path


def restore_default(name: str) -> dict[str, Any]:
    """从默认快照恢复配置"""
    default_path = _BACKUP_DIR / f"{name}_default.yaml"
    if not default_path.exists():
        raise FileNotFoundError(f"未找到默认配置: {default_path}")
    target = CONFIG_FILES[name]
    shutil.copy2(default_path, target)
    return load_config(name)


def has_default(name: str) -> bool:
    """检查是否存在默认快照"""
    return (_BACKUP_DIR / f"{name}_default.yaml").exists()


def list_backups(name: str) -> list[dict[str, Any]]:
    """列出指定配置的备份历史"""
    _ensure_backup_dir()
    backups = []
    for f in sorted(_BACKUP_DIR.glob(f"{name}_*.yaml"), reverse=True):
        if f.name.endswith("_default.yaml"):
            continue
        stat = f.stat()
        backups.append({
            "path": str(f),
            "name": f.name,
            "size": stat.st_size,
            "modified": datetime.fromtimestamp(stat.st_mtime).strftime("%Y-%m-%d %H:%M:%S"),
        })
    return backups


def restore_from_backup(name: str, backup_path: str) -> dict[str, Any]:
    """从指定备份恢复"""
    src = Path(backup_path)
    if not src.exists():
        raise FileNotFoundError(f"备份文件不存在: {backup_path}")
    target = CONFIG_FILES[name]
    shutil.copy2(src, target)
    return load_config(name)
