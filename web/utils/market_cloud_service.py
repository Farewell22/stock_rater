# -*- coding: utf-8 -*-
"""
大盘云图服务层

封装云图数据抓取、查询、导出功能，供 Streamlit 页面和定时任务调用。
"""
from __future__ import annotations

import logging
import zipfile
from datetime import datetime
from io import BytesIO
from pathlib import Path
from typing import Any

import pandas as pd
import yaml

logger = logging.getLogger(__name__)

_CONFIG_PATH = Path(__file__).resolve().parent.parent.parent / "config" / "market_cloud.yaml"


def _load_config() -> dict:
    with open(_CONFIG_PATH, "r", encoding="utf-8") as f:
        return yaml.safe_load(f) or {}


# ── 定时触发入口 ──────────────────────────────────────────

def trigger_a_stock_midday() -> dict[str, Any]:
    """A股午间快照触发入口。"""
    logger.info("触发A股午间快照抓取")
    from pipeline.data_source import is_trading_day
    if not is_trading_day():
        logger.info("非交易日，跳过A股午间云图抓取")
        return {"skipped": True, "reason": "非交易日"}
    result = trigger_cloud_fetch("A")
    logger.info(f"A股午间快照完成: {result}")
    return result


def trigger_a_stock_close() -> dict[str, Any]:
    """A股收盘快照触发入口。"""
    logger.info("触发A股收盘快照抓取")
    from pipeline.data_source import is_trading_day
    if not is_trading_day():
        logger.info("非交易日，跳过A股收盘云图抓取")
        return {"skipped": True, "reason": "非交易日"}
    result = trigger_cloud_fetch("A")
    logger.info(f"A股收盘快照完成: {result}")
    return result


def trigger_us_stock() -> dict[str, Any]:
    """美股快照触发入口。"""
    logger.info("触发美股快照抓取")
    result = trigger_cloud_fetch("US")
    logger.info(f"美股快照完成: {result}")
    return result


def trigger_cloud_fetch(market: str, trade_date: str = "") -> dict[str, Any]:
    """核心抓取+入库函数。

    Args:
        market: "A" 或 "US"
        trade_date: 指定日期 (YYYY-MM-DD)，空表示实时

    Returns:
        {"snapshot_id": int, "market": str, "stock_count": int, ...}
    """
    config = _load_config()

    from pipeline.market_cloud_fetcher import MarketCloudFetcher
    fetcher = MarketCloudFetcher(config)

    if market == "A":
        data = fetcher.fetch_a_stock(trade_date)
    else:
        data = fetcher.fetch_us_stock()

    if not data.get("stocks"):
        logger.warning(f"{market}市场云图数据为空")
        return {"error": "数据抓取失败", "market": market}

    from pipeline.market_cloud_db import MarketCloudDB
    with MarketCloudDB() as db:
        snapshot_id = db.save_snapshot(data)

    if snapshot_id is None:
        logger.info(f"{market}市场 {data['snapshot_time']} 快照已存在，跳过")
        return {"skipped": True, "reason": "快照已存在", "market": market}

    return {
        "snapshot_id": snapshot_id,
        "market": market,
        "snapshot_time": data["snapshot_time"],
        "stock_count": len(data.get("stocks", [])),
        "sector_count": len(data.get("sectors", [])),
    }


# ── 查询接口 ──────────────────────────────────────────

def get_latest_cloud(market: str) -> dict[str, Any] | None:
    """获取最新云图快照（含板块和个股数据）。"""
    from pipeline.market_cloud_db import MarketCloudDB
    with MarketCloudDB() as db:
        snapshot = db.get_latest_snapshot(market)
        if snapshot is None:
            return None
        snapshot["sectors"] = db.get_sectors(snapshot["id"])
        snapshot["stocks"] = db.get_stocks(snapshot["id"])
        return snapshot


def get_cloud_detail(snapshot_id: int) -> dict[str, Any] | None:
    """获取快照详情（含板块和个股数据）。"""
    from pipeline.market_cloud_db import MarketCloudDB
    with MarketCloudDB() as db:
        snapshot = db.get_snapshot_by_id(snapshot_id)
        if snapshot is None:
            return None
        snapshot["sectors"] = db.get_sectors(snapshot_id)
        snapshot["stocks"] = db.get_stocks(snapshot_id)
        return snapshot


def list_snapshots(market: str, limit: int = 30) -> list[dict[str, Any]]:
    """列出最近的快照。"""
    from pipeline.market_cloud_db import MarketCloudDB
    with MarketCloudDB() as db:
        return db.list_snapshots(market, limit)


# ── 导出接口 ──────────────────────────────────────────

def export_cloud_csv(market: str, start: str, end: str) -> bytes:
    """导出板块数据为 CSV (utf-8-sig)。"""
    from pipeline.market_cloud_db import MarketCloudDB
    with MarketCloudDB() as db:
        rows = db.export_data(market, start, end)
    if not rows:
        return b""
    df = pd.DataFrame(rows)
    return df.to_csv(index=False).encode("utf-8-sig")


def export_cloud_xlsx(market: str, start: str, end: str) -> bytes:
    """导出板块数据为 XLSX。"""
    from pipeline.market_cloud_db import MarketCloudDB
    with MarketCloudDB() as db:
        rows = db.export_data(market, start, end)
    if not rows:
        return b""
    df = pd.DataFrame(rows)
    buf = BytesIO()
    df.to_excel(buf, index=False, engine="openpyxl")
    return buf.getvalue()


def export_cloud_zip(market: str, start: str, end: str,
                     fmt: str = "csv") -> bytes:
    """导出时间段内每日数据为 ZIP 包。

    Args:
        market: "A" 或 "US"
        start: 开始日期 YYYY-MM-DD
        end: 结束日期 YYYY-MM-DD
        fmt: "csv" 或 "xlsx"

    Returns:
        ZIP 文件的 bytes
    """
    from pipeline.market_cloud_db import MarketCloudDB
    with MarketCloudDB() as db:
        snapshots = []
        # 获取日期范围内的所有快照
        from datetime import timedelta
        current = datetime.strptime(start, "%Y-%m-%d")
        end_dt = datetime.strptime(end, "%Y-%m-%d")
        while current <= end_dt:
            date_str = current.strftime("%Y-%m-%d")
            day_snaps = db.get_snapshots_by_date(market, date_str)
            snapshots.extend(day_snaps)
            current += timedelta(days=1)

        if not snapshots:
            return b""

        buf = BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
            for snap in snapshots:
                snap_id = snap["id"]
                snap_date = snap["snapshot_date"]
                snap_time = snap["snapshot_time"].replace(":", "").replace(" ", "_")

                sectors = db.get_sectors(snap_id)
                stocks = db.get_stocks(snap_id)

                # 板块数据
                if sectors:
                    df_sec = pd.DataFrame(sectors)
                    if fmt == "xlsx":
                        sec_buf = BytesIO()
                        df_sec.to_excel(sec_buf, index=False, engine="openpyxl")
                        zf.writestr(f"{snap_date}_{snap_time}_sectors.xlsx",
                                    sec_buf.getvalue())
                    else:
                        zf.writestr(f"{snap_date}_{snap_time}_sectors.csv",
                                    df_sec.to_csv(index=False).encode("utf-8-sig"))

                # 个股数据
                if stocks:
                    df_stk = pd.DataFrame(stocks)
                    if fmt == "xlsx":
                        stk_buf = BytesIO()
                        df_stk.to_excel(stk_buf, index=False, engine="openpyxl")
                        zf.writestr(f"{snap_date}_{snap_time}_stocks.xlsx",
                                    stk_buf.getvalue())
                    else:
                        zf.writestr(f"{snap_date}_{snap_time}_stocks.csv",
                                    df_stk.to_csv(index=False).encode("utf-8-sig"))

        return buf.getvalue()
