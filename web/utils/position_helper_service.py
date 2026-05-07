# -*- coding: utf-8 -*-
"""
持仓助手服务层 — 封装 PositionHelperDB 的 CRUD 和手动执行
"""
from __future__ import annotations

from typing import Any

from pipeline.position_helper_db import PositionHelperDB


# ── 持仓池管理 ───────────────────────────────────────────────

def get_ph_pool_stocks(hold_type: str | None = None) -> list[dict[str, Any]]:
    with PositionHelperDB() as db:
        return db.list_pool_stocks(hold_type=hold_type)


def add_ph_pool_stock(code: str, name: str = "", shares: int = 0,
                      avg_cost: float = 0.0, hold_type: str = "heavy",
                      notes: str = "", buy_date: str = "") -> bool:
    with PositionHelperDB() as db:
        db.add_pool_stock(code, name, shares, avg_cost, hold_type, notes, buy_date)
    return True


def remove_ph_pool_stock(code: str) -> bool:
    with PositionHelperDB() as db:
        return db.remove_pool_stock(code)


def update_ph_position(code: str, shares: int | None = None,
                        avg_cost: float | None = None,
                        hold_type: str | None = None,
                        notes: str | None = None) -> bool:
    with PositionHelperDB() as db:
        return db.update_position(code, shares, avg_cost, hold_type, notes)


def get_ph_position(code: str) -> dict | None:
    with PositionHelperDB() as db:
        return db.get_position(code)


# ── 交易记录 ─────────────────────────────────────────────────

def add_ph_transaction(code: str, trans_type: str, price: float,
                        shares: int, trans_date: str,
                        notes: str = "") -> dict:
    """添加交易记录。返回包含 closed 键的字典。"""
    with PositionHelperDB() as db:
        # 获取股票名称
        pos = db.get_position(code)
        name = pos["name"] if pos else ""

        return db.add_transaction(code, name, trans_type, price,
                                  shares, trans_date, notes)


def list_ph_transactions(code: str | None = None,
                         limit: int = 100) -> list[dict]:
    with PositionHelperDB() as db:
        return db.list_transactions(code=code, limit=limit)


# ── 清仓历史 ─────────────────────────────────────────────────

def list_ph_closed_positions(limit: int = 50) -> list[dict]:
    with PositionHelperDB() as db:
        return db.list_closed_positions(limit=limit)


def get_ph_closed_stats() -> dict:
    with PositionHelperDB() as db:
        return db.get_closed_position_stats()


# ── 分析运行 ─────────────────────────────────────────────────

def list_ph_analysis_runs(limit: int = 30) -> list[dict]:
    with PositionHelperDB() as db:
        return db.list_ph_analysis_runs(limit=limit)


def get_ph_analysis_run(run_id: int) -> dict | None:
    with PositionHelperDB() as db:
        return db.get_ph_analysis_run(run_id)


def delete_ph_analysis_run(run_id: int) -> bool:
    with PositionHelperDB() as db:
        return db.delete_ph_analysis_run(run_id)


# ── 分析结果 ─────────────────────────────────────────────────

def get_ph_analysis_results(run_id: int) -> list[dict]:
    with PositionHelperDB() as db:
        return db.get_ph_analysis_results(run_id)


def get_ph_latest_results() -> list[dict]:
    with PositionHelperDB() as db:
        return db.get_latest_results()


def get_ph_stock_history(code: str, days: int = 60) -> list[dict]:
    with PositionHelperDB() as db:
        return db.get_stock_analysis_history(code, days)


# ── 触发执行 ─────────────────────────────────────────────────

def trigger_position_helper_run() -> dict[str, Any]:
    """触发一次持仓助手分析执行。返回结果摘要"""
    import yaml
    from pathlib import Path

    config_path = (Path(__file__).resolve().parent.parent.parent /
                   "config" / "position_helper.yaml")
    with open(config_path, "r", encoding="utf-8") as f:
        config = yaml.safe_load(f)

    from pipeline.position_helper import run_position_helper_cycle
    return run_position_helper_cycle(config)
