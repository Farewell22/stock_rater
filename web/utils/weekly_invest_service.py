# -*- coding: utf-8 -*-
"""
周线定投服务层 — 封装 WeeklyInvestDB 的 CRUD 和手动执行
"""
from __future__ import annotations

from typing import Any

from pipeline.weekly_invest_db import WeeklyInvestDB


def get_wi_pool_stocks(tag: str | None = None) -> list[dict[str, Any]]:
    with WeeklyInvestDB() as db:
        return db.list_pool_stocks(tag=tag)


def add_wi_pool_stock(code: str, name: str = "", tags: str = "",
                      notes: str = "") -> bool:
    with WeeklyInvestDB() as db:
        db.add_pool_stock(code, name=name, tags=tags, notes=notes)
    return True


def remove_wi_pool_stock(code: str) -> bool:
    with WeeklyInvestDB() as db:
        return db.remove_pool_stock(code)


def import_wi_pool_stocks_batch(stocks: list[tuple[str, str]]) -> int:
    """批量导入标的到池中。返回成功添加的数量"""
    with WeeklyInvestDB() as db:
        return db.add_pool_stocks_batch(stocks)


def get_latest_wi_results() -> dict[str, dict[str, Any]]:
    """获取最新一次运行的监控结果，返回 {code: result_dict} 映射。"""
    with WeeklyInvestDB() as db:
        results = db.get_latest_results()
    return {r["code"]: r for r in results}


def trigger_weekly_invest_run() -> dict[str, Any]:
    """触发一次周线定投监控执行。返回结果摘要"""
    import yaml
    from pathlib import Path

    config_path = (Path(__file__).resolve().parent.parent.parent
                   / "config" / "weekly_invest.yaml")
    with open(config_path, "r", encoding="utf-8") as f:
        config = yaml.safe_load(f)

    from pipeline.weekly_invest import run_weekly_invest_cycle
    return run_weekly_invest_cycle(config)
