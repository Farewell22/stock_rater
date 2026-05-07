# -*- coding: utf-8 -*-
"""
监控池服务 — 封装 MonitorDB 的股票池 CRUD 和手动执行
"""
from __future__ import annotations

from typing import Any

from pipeline.monitor_db import MonitorDB


def get_pool_stocks(tag: str | None = None) -> list[dict[str, Any]]:
    with MonitorDB() as db:
        return db.list_pool_stocks(tag=tag)


def add_pool_stock(code: str, name: str = "", tags: str = "", notes: str = "") -> bool:
    with MonitorDB() as db:
        db.add_pool_stock(code, name=name, tags=tags, notes=notes)
    return True


def remove_pool_stock(code: str) -> bool:
    with MonitorDB() as db:
        return db.remove_pool_stock(code)


def import_pool_stocks_batch(stocks: list[tuple[str, str]]) -> int:
    """批量导入股票到池中。返回成功添加的数量"""
    with MonitorDB() as db:
        return db.add_pool_stocks_batch(stocks)


def parse_stock_input(text: str) -> list[tuple[str, str]]:
    """解析文本输入，返回 [(code, name), ...]

    支持格式:
      - "000423 东阿阿胶"
      - "000423"  (name 为空)
    每行一个
    """
    result = []
    for line in text.strip().splitlines():
        line = line.strip()
        if not line:
            continue
        parts = line.split(None, 1)
        code = parts[0].strip()
        if len(code) == 6 and code.isdigit():
            name = parts[1].strip() if len(parts) > 1 else ""
            result.append((code, name))
    return result


def trigger_monitor_run() -> dict[str, Any]:
    """触发一次监控执行。返回结果摘要"""
    import yaml
    from pathlib import Path

    config_path = Path(__file__).resolve().parent.parent.parent / "config" / "stock_monitor.yaml"
    with open(config_path, "r", encoding="utf-8") as f:
        config = yaml.safe_load(f)

    from pipeline.monitor import run_daily_cycle
    return run_daily_cycle(config)
