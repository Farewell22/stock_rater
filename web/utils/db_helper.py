# -*- coding: utf-8 -*-
"""
数据库辅助函数 — 薄封装 StockRaterDB 和 MonitorDB

无状态函数，每次调用开短连接，适合 Streamlit 无状态模型
"""
from __future__ import annotations

from typing import Any

from pipeline.db import StockRaterDB
from pipeline.monitor_db import MonitorDB
from pipeline.weekly_invest_db import WeeklyInvestDB


# ══════════════════════════════════════════════════════
# 评分数据库 (stock_rater.db)
# ══════════════════════════════════════════════════════

def list_rating_runs(limit: int = 50) -> list[dict[str, Any]]:
    with StockRaterDB() as db:
        return db.list_runs(limit=limit)


def get_rating_run(run_id: int) -> dict[str, Any] | None:
    with StockRaterDB() as db:
        return db.get_run(run_id)


def query_rating_results(run_id: int, **filters) -> list[dict[str, Any]]:
    with StockRaterDB() as db:
        return db.query_results(run_id, **filters)


def get_all_rating_results(run_id: int) -> list[dict[str, Any]]:
    with StockRaterDB() as db:
        return db.get_rating_results(run_id)


def annotate_stock(run_id: int, code: str, **kwargs) -> bool:
    with StockRaterDB() as db:
        return db.annotate_stock(run_id, code, **kwargs)


def get_annotations(run_id: int) -> list[dict[str, Any]]:
    with StockRaterDB() as db:
        return db.get_annotations(run_id)


def rename_run(run_id: int, name: str) -> bool:
    with StockRaterDB() as db:
        return db.update_run_name(run_id, name)


def delete_rating_run(run_id: int) -> bool:
    with StockRaterDB() as db:
        return db.delete_run(run_id)


def get_successful_picks(limit: int = 100) -> list[dict[str, Any]]:
    with StockRaterDB() as db:
        return db.get_successful_picks(limit=limit)


def query_rating_results_with_annotations(run_id: int, **filters) -> list[dict[str, Any]]:
    with StockRaterDB() as db:
        return db.query_results_with_annotations(run_id, **filters)


def get_rating_annotation_stats(run_id: int) -> dict[str, Any]:
    with StockRaterDB() as db:
        return db.get_annotation_stats(run_id)


def get_rating_kline_by_annotation(run_id: int, is_successful: bool) -> list[dict[str, Any]]:
    with StockRaterDB() as db:
        return db.get_kline_by_annotation_status(run_id, is_successful)


def clear_rating_annotation(run_id: int, code: str) -> bool:
    with StockRaterDB() as db:
        return db.clear_annotation(run_id, code)


# ══════════════════════════════════════════════════════
# 监控数据库 (stock_monitor.db)
# ══════════════════════════════════════════════════════

def list_pool_stocks(tag: str | None = None) -> list[dict[str, Any]]:
    with MonitorDB() as db:
        return db.list_pool_stocks(tag=tag)


def get_active_pool_codes() -> list[str]:
    with MonitorDB() as db:
        return db.get_active_pool_codes()


def list_monitor_runs(limit: int = 30) -> list[dict[str, Any]]:
    with MonitorDB() as db:
        return db.list_monitor_runs(limit=limit)


def get_monitor_run(run_id: int) -> dict[str, Any] | None:
    with MonitorDB() as db:
        return db.get_monitor_run(run_id)


def query_monitor_results(run_id: int, **filters) -> list[dict[str, Any]]:
    with MonitorDB() as db:
        return db.query_monitor_results(run_id, **filters)


def get_monitor_results(run_id: int) -> list[dict[str, Any]]:
    with MonitorDB() as db:
        return db.get_monitor_results(run_id)


def get_stock_history(code: str, days: int = 60) -> list[dict[str, Any]]:
    with MonitorDB() as db:
        return db.get_stock_history(code, days=days)


def delete_monitor_run(run_id: int) -> bool:
    with MonitorDB() as db:
        return db.delete_monitor_run(run_id)


def annotate_monitor_stock(run_id: int, code: str, **kwargs) -> bool:
    with MonitorDB() as db:
        return db.annotate_stock(run_id, code, **kwargs)


def get_monitor_annotations(run_id: int) -> list[dict[str, Any]]:
    with MonitorDB() as db:
        return db.get_annotations(run_id)


def query_monitor_results_with_annotations(run_id: int, **filters) -> list[dict[str, Any]]:
    with MonitorDB() as db:
        return db.query_results_with_annotations(run_id, **filters)


def get_monitor_annotation_stats(run_id: int) -> dict[str, Any]:
    with MonitorDB() as db:
        return db.get_annotation_stats(run_id)


def get_monitor_kline_by_annotation(run_id: int, is_successful: bool) -> list[dict[str, Any]]:
    with MonitorDB() as db:
        return db.get_kline_by_annotation_status(run_id, is_successful)


def clear_monitor_annotation(run_id: int, code: str) -> bool:
    with MonitorDB() as db:
        return db.clear_annotation(run_id, code)


# ══════════════════════════════════════════════════════
# 共享导出
# ══════════════════════════════════════════════════════

def export_kline_zip(run_id: int, is_successful: bool,
                     db_type: str = "rater") -> bytes:
    """导出标记为成功/失败的个股K线数据为ZIP压缩包。"""
    import zipfile
    import pandas as pd
    from io import BytesIO

    if db_type == "rater":
        rows = get_rating_kline_by_annotation(run_id, is_successful)
    elif db_type == "brick":
        rows = get_brick_kline_by_annotation(run_id, is_successful)
    else:
        rows = get_monitor_kline_by_annotation(run_id, is_successful)

    if not rows:
        return b""

    df_all = pd.DataFrame(rows)
    buf = BytesIO()
    with zipfile.ZipFile(buf, 'w', zipfile.ZIP_DEFLATED) as zf:
        for code, group in df_all.groupby('code'):
            csv_bytes = group.drop(columns=['code']).to_csv(index=False).encode('utf-8')
            zf.writestr(f"{code}.csv", csv_bytes)
    return buf.getvalue()


# ══════════════════════════════════════════════════════
# 一键复盘
# ══════════════════════════════════════════════════════

def _init_data_source():
    """从全局配置初始化数据源。"""
    from pipeline.data_source import create_source_from_global_config
    return create_source_from_global_config()


def _calc_return(source, code: str, run_date: str,
                 close_price: float, days: int) -> float | None:
    """计算第 N 个交易日收盘价相比原始收盘价的收益率(%)。"""
    import pandas as pd

    df = source.fetch_kline_after(code, run_date)
    if df.empty:
        return None
    run_dt = pd.Timestamp(run_date)
    after = df[df["date"] > run_dt].sort_values("date")
    if len(after) < days:
        return None
    nth_close = float(after.iloc[days - 1]["close"])
    return round((nth_close - close_price) / close_price * 100, 2)


def _check_trading_days(source, run_date: str, review_days: int,
                        sample_results: list) -> dict | None:
    """检查交易日数据是否足够复盘，不足则返回错误dict。

    遍历所有股票样本，只要有一只满足要求即通过；
    个别数据不足的股票在实际复盘时会被 skip。
    """
    import pandas as pd

    has_valid = False
    for r in sample_results:
        code = r.get("code", "")
        if not r.get("close_price"):
            continue
        has_valid = True
        df = source.fetch_kline_after(code, run_date)
        if df.empty:
            continue
        run_dt = pd.Timestamp(run_date)
        after = df[df["date"] > run_dt]
        if len(after) >= review_days:
            return None
    if not has_valid:
        return {"error": "未满足复盘期限：无有效的股票数据"}
    return {"error": f"未满足复盘期限：所有样本股票均未获取到足够的交易日数据"
                     f"（需至少 {review_days} 个）"}


def batch_review_rating(run_id: int, run_date: str,
                        review_days: int) -> dict:
    """评分库一键复盘。

    Args:
        run_id: 运行记录 ID
        run_date: 运行日期 YYYY-MM-DD
        review_days: 3 或 7

    Returns:
        {"success": int, "fail": int, "skipped": int, "errors": list}
    """
    results = get_all_rating_results(run_id)
    if not results:
        return {"error": "该运行记录无评分结果"}

    source = _init_data_source()
    err = _check_trading_days(source, run_date, review_days, results)
    if err:
        return err
    review_data = []
    success_count = fail_count = skipped = 0
    errors = []

    for r in results:
        code = r["code"]
        close_price = r.get("close_price", 0)
        if not close_price:
            skipped += 1
            continue
        try:
            ret = _calc_return(source, code, run_date, close_price, review_days)
        except Exception as e:
            errors.append(f"{code}: {e}")
            skipped += 1
            continue
        if ret is None:
            skipped += 1
            continue
        is_successful = ret >= 3.0
        if is_successful:
            success_count += 1
        else:
            fail_count += 1
        item = {
            "code": code,
            "is_successful": is_successful,
        }
        # 按复盘天数写入对应字段
        if review_days == 3:
            item["return_3d"] = ret
        else:
            item["return_7d"] = ret
        review_data.append(item)

    if review_data:
        with StockRaterDB() as db:
            db.batch_update_review(run_id, review_data)

    return {
        "success": success_count,
        "fail": fail_count,
        "skipped": skipped,
        "errors": errors,
    }


def batch_review_monitor(run_id: int, run_date: str,
                         review_days: int) -> dict:
    """监控库一键复盘。逻辑与评分库一致。"""
    results = get_monitor_results(run_id)
    if not results:
        return {"error": "该运行记录无监控结果"}

    source = _init_data_source()
    err = _check_trading_days(source, run_date, review_days, results)
    if err:
        return err
    review_data = []
    success_count = fail_count = skipped = 0
    errors = []

    for r in results:
        code = r["code"]
        close_price = r.get("close_price", 0)
        if not close_price:
            skipped += 1
            continue
        try:
            ret = _calc_return(source, code, run_date, close_price, review_days)
        except Exception as e:
            errors.append(f"{code}: {e}")
            skipped += 1
            continue
        if ret is None:
            skipped += 1
            continue
        is_successful = ret >= 3.0
        if is_successful:
            success_count += 1
        else:
            fail_count += 1
        item = {
            "code": code,
            "is_successful": is_successful,
        }
        if review_days == 3:
            item["return_3d"] = ret
        else:
            item["return_7d"] = ret
        review_data.append(item)

    if review_data:
        with MonitorDB() as db:
            db.batch_update_review(run_id, review_data)

    return {
        "success": success_count,
        "fail": fail_count,
        "skipped": skipped,
        "errors": errors,
    }


# ══════════════════════════════════════════════════════
# 周线定投数据库 (weekly_invest.db)
# ══════════════════════════════════════════════════════

def list_wi_pool_stocks(tag: str | None = None) -> list[dict[str, Any]]:
    with WeeklyInvestDB() as db:
        return db.list_pool_stocks(tag=tag)


def list_wi_monitor_runs(limit: int = 30) -> list[dict[str, Any]]:
    with WeeklyInvestDB() as db:
        return db.list_wi_monitor_runs(limit=limit)


def get_wi_monitor_run(run_id: int) -> dict[str, Any] | None:
    with WeeklyInvestDB() as db:
        return db.get_wi_monitor_run(run_id)


def get_wi_monitor_results(run_id: int) -> list[dict[str, Any]]:
    with WeeklyInvestDB() as db:
        return db.get_wi_monitor_results(run_id)


def get_wi_stock_history(code: str, days: int = 60) -> list[dict[str, Any]]:
    with WeeklyInvestDB() as db:
        return db.get_stock_history(code, days=days)


def delete_wi_monitor_run(run_id: int) -> bool:
    with WeeklyInvestDB() as db:
        return db.delete_wi_monitor_run(run_id)


def list_triggered_signals(limit: int = 100,
                           code: str | None = None,
                           alert_level: str | None = None) -> list[dict[str, Any]]:
    """查询触发信号记录。"""
    with WeeklyInvestDB() as db:
        return db.list_triggered_signals(limit=limit, code=code,
                                         alert_level=alert_level)


def get_triggered_stats() -> dict[str, Any]:
    """获取触发统计信息。"""
    with WeeklyInvestDB() as db:
        return db.get_triggered_stats()


# ══════════════════════════════════════════════════════
# Brick评分数据库 (brick_rater.db)
# ══════════════════════════════════════════════════════

from pipeline.brick_rater_db import BrickRaterDB as _BrickRaterDB


def list_brick_runs(limit: int = 50) -> list[dict[str, Any]]:
    with _BrickRaterDB() as db:
        return db.list_runs(limit=limit)


def get_brick_run(run_id: int) -> dict[str, Any] | None:
    with _BrickRaterDB() as db:
        return db.get_run(run_id)


def query_brick_results(run_id: int, **filters) -> list[dict[str, Any]]:
    with _BrickRaterDB() as db:
        return db.query_results(run_id, **filters)


def get_all_brick_results(run_id: int) -> list[dict[str, Any]]:
    with _BrickRaterDB() as db:
        return db.get_rating_results(run_id)


def annotate_brick_stock(run_id: int, code: str, **kwargs) -> bool:
    with _BrickRaterDB() as db:
        return db.annotate_stock(run_id, code, **kwargs)


def get_brick_annotations(run_id: int) -> list[dict[str, Any]]:
    with _BrickRaterDB() as db:
        return db.get_annotations(run_id)


def rename_brick_run(run_id: int, name: str) -> bool:
    with _BrickRaterDB() as db:
        return db.update_run_name(run_id, name)


def delete_brick_run(run_id: int) -> bool:
    with _BrickRaterDB() as db:
        return db.delete_run(run_id)


def get_brick_successful_picks(limit: int = 100) -> list[dict[str, Any]]:
    with _BrickRaterDB() as db:
        return db.get_successful_picks(limit=limit)


def query_brick_results_with_annotations(run_id: int, **filters) -> list[dict[str, Any]]:
    with _BrickRaterDB() as db:
        return db.query_results_with_annotations(run_id, **filters)


def get_brick_annotation_stats(run_id: int) -> dict[str, Any]:
    with _BrickRaterDB() as db:
        return db.get_annotation_stats(run_id)


def get_brick_kline_by_annotation(run_id: int, is_successful: bool) -> list[dict[str, Any]]:
    with _BrickRaterDB() as db:
        return db.get_kline_by_annotation_status(run_id, is_successful)


def clear_brick_annotation(run_id: int, code: str) -> bool:
    with _BrickRaterDB() as db:
        return db.clear_annotation(run_id, code)


def batch_review_brick(run_id: int, run_date: str,
                       review_days: int) -> dict:
    """砖型图评分库一键复盘。"""
    results = get_all_brick_results(run_id)
    if not results:
        return {"error": "该运行记录无评分结果"}

    source = _init_data_source()
    err = _check_trading_days(source, run_date, review_days, results)
    if err:
        return err
    review_data = []
    success_count = fail_count = skipped = 0
    errors = []

    for r in results:
        code = r["code"]
        close_price = r.get("close_price", 0)
        if not close_price:
            skipped += 1
            continue
        try:
            ret = _calc_return(source, code, run_date, close_price, review_days)
        except Exception as e:
            errors.append(f"{code}: {e}")
            skipped += 1
            continue
        if ret is None:
            skipped += 1
            continue
        is_successful = ret >= 3.0
        if is_successful:
            success_count += 1
        else:
            fail_count += 1
        item = {"code": code, "is_successful": is_successful}
        if review_days == 3:
            item["return_3d"] = ret
        else:
            item["return_7d"] = ret
        review_data.append(item)

    if review_data:
        with _BrickRaterDB() as db:
            db.batch_update_review(run_id, review_data)

    return {
        "success": success_count,
        "fail": fail_count,
        "skipped": skipped,
        "errors": errors,
    }


# ══════════════════════════════════════════════════════
# 大盘云图数据库 (market_cloud.db)
# ══════════════════════════════════════════════════════

from pipeline.market_cloud_db import MarketCloudDB


def list_cloud_snapshots(market: str, limit: int = 30) -> list[dict[str, Any]]:
    with MarketCloudDB() as db:
        return db.list_snapshots(market, limit)


def get_cloud_snapshot(snapshot_id: int) -> dict[str, Any] | None:
    with MarketCloudDB() as db:
        return db.get_snapshot_by_id(snapshot_id)


def get_cloud_sectors(snapshot_id: int) -> list[dict[str, Any]]:
    with MarketCloudDB() as db:
        return db.get_sectors(snapshot_id)


def get_cloud_stocks(snapshot_id: int, limit: int = 0) -> list[dict[str, Any]]:
    with MarketCloudDB() as db:
        return db.get_stocks(snapshot_id, limit)


def export_cloud_data(market: str, start: str, end: str) -> list[dict[str, Any]]:
    with MarketCloudDB() as db:
        return db.export_data(market, start, end)


def export_cloud_stocks_data(market: str, start: str, end: str) -> list[dict[str, Any]]:
    with MarketCloudDB() as db:
        return db.export_stocks_data(market, start, end)


def delete_cloud_snapshot(snapshot_id: int) -> bool:
    with MarketCloudDB() as db:
        return db.delete_snapshot(snapshot_id)
