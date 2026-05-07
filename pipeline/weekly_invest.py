# -*- coding: utf-8 -*-
"""
Stock_rater 周线定投监控模块

功能：
  - 定投标的池管理（增删查、导入）
  - 定期计算周线/日线KDJ J值
  - 阈值判定（橙色/黄色告警）
  - 触发通知

用法：
  python -m pipeline.weekly_invest run
  python -m pipeline.weekly_invest pool list
  python -m pipeline.weekly_invest pool add 510890 "低波红利ETF"
"""
from __future__ import annotations

import logging
import sys
from pathlib import Path

if __name__ == "__main__" and __package__ is None:
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import yaml

from pipeline.weekly_invest_db import WeeklyInvestDB
from pipeline.notify.factory import NotifierFactory
from pipeline.position_helper import compute_zx_lines

_PROJECT_ROOT = Path(__file__).resolve().parent.parent
_DEFAULT_CONFIG_PATH = _PROJECT_ROOT / "config" / "weekly_invest.yaml"

logger = logging.getLogger(__name__)


def _load_config(config_path: Path | None = None) -> dict:
    """加载周线定投配置。"""
    path = config_path or _DEFAULT_CONFIG_PATH
    if not path.exists():
        print(f"[错误] 配置文件不存在: {path}")
        sys.exit(1)
    with open(path, "r", encoding="utf-8") as f:
        return yaml.safe_load(f)


def _calc_j_percentile(j_vals: list[float], current_j: float) -> float | None:
    """计算当前J值在历史J值中的分位排名（expanding window）。

    返回 0~100 的百分位值，数据不足20条时返回 None。
    """
    if len(j_vals) < 20:
        return None
    rank = sum(1 for v in j_vals if v <= current_j)
    return round(rank / len(j_vals) * 100, 1)


def _calc_bull_bear_signal(weekly_rows: list, config: dict) -> dict:
    """基于周线 MA27/MA47 检测牛熊转换信号。

    Returns:
        dict with: ma27_value, ma47_value, bull_bear_signal, bull_bear_desc
        bull_bear_signal 为 None 表示功能未启用或数据不足
    """
    from pipeline.stock_rater import calc_ma

    bb_cfg = config.get("bull_bear", {})
    if not bb_cfg.get("enabled", False):
        return {"ma27_value": None, "ma47_value": None,
                "bull_bear_signal": None, "bull_bear_desc": ""}

    ma27_period = bb_cfg.get("ma27_period", 27)
    ma47_period = bb_cfg.get("ma47_period", 47)
    min_weeks = bb_cfg.get("min_weeks", 50)

    if len(weekly_rows) < min_weeks:
        logger.debug("周线数据不足（需>= %d 根，实际 %d），跳过牛熊检测",
                     min_weeks, len(weekly_rows))
        return {"ma27_value": None, "ma47_value": None,
                "bull_bear_signal": None, "bull_bear_desc": ""}

    w_closes = [r.close for r in weekly_rows]
    ma27_vals = calc_ma(w_closes, ma27_period)
    ma47_vals = calc_ma(w_closes, ma47_period)

    idx = len(weekly_rows) - 1
    ma27_now = ma27_vals[idx]
    ma47_now = ma47_vals[idx]
    ma27_prev = ma27_vals[idx - 1]
    ma47_prev = ma47_vals[idx - 1]

    current_close = w_closes[idx]
    prev_close = w_closes[idx - 1]

    signal = None
    desc = ""

    # 熊转牛（蓝色）：前一根收盘 <= MA47，当前收盘 > MA47
    if (ma47_prev is not None and ma47_now is not None
            and prev_close <= ma47_prev
            and current_close > ma47_now):
        signal = "bear_to_bull"
        desc = f"收盘{current_close:.2f}上穿MA47({ma47_now:.2f})"

    # 牛转熊（紫色）：前一根收盘 >= MA27，当前收盘 < MA27
    elif (ma27_prev is not None and ma27_now is not None
            and prev_close >= ma27_prev
            and current_close < ma27_now):
        signal = "bull_to_bear"
        desc = f"收盘{current_close:.2f}下穿MA27({ma27_now:.2f})"

    return {
        "ma27_value": round(ma27_now, 2) if ma27_now is not None else None,
        "ma47_value": round(ma47_now, 2) if ma47_now is not None else None,
        "bull_bear_signal": signal,
        "bull_bear_desc": desc,
    }


def _fetch_and_calc(code: str, source, config: dict,
                    pool_name: str = "") -> dict | None:
    """获取单只标的的K线数据，计算周线/日线KDJ J值。

    Returns:
        dict with keys: code, name, close_price, weekly_j, daily_j,
                        alert_level, weekly_j_percentile, daily_j_percentile
        或 None（数据不足时）
    """
    from pipeline.stock_rater import calc_kdj, daily_to_weekly, KLineRow

    fetch_cfg = config.get("fetch", {})
    start = str(fetch_cfg.get("start", "20240101"))
    end = str(fetch_cfg.get("end", "today"))
    if end.lower() == "today":
        from datetime import date
        end = date.today().strftime("%Y%m%d")

    # 获取日线数据
    try:
        df = source.fetch_kline(code, start, end)
    except Exception as e:
        logger.warning("获取 %s K线失败: %s", code, e)
        return None

    if df is None or df.empty or len(df) < 9:
        logger.debug("%s 数据不足（需>=9根K线，实际%d），跳过", code, len(df) if df is not None else 0)
        return None

    # DataFrame → KLineRow 列表
    rows = []
    for _, r in df.iterrows():
        rows.append(KLineRow(
            date=str(r["date"])[:10],
            open=float(r["open"]),
            close=float(r["close"]),
            high=float(r["high"]),
            low=float(r["low"]),
            volume=float(r["volume"]),
        ))

    # 日线 KDJ
    daily_highs = [r.high for r in rows]
    daily_lows = [r.low for r in rows]
    daily_closes = [r.close for r in rows]
    _, _, daily_j_vals = calc_kdj(daily_highs, daily_lows, daily_closes)
    current_daily_j = daily_j_vals[-1]

    # 周线 KDJ
    weekly_rows = daily_to_weekly(rows)
    if len(weekly_rows) < 9:
        logger.debug("%s 周线数据不足（需>=9根，实际%d），仅使用日线", code, len(weekly_rows))
        current_weekly_j = 50.0  # 无足够周线数据时给中性值
        weekly_j_percentile = None
    else:
        w_highs = [r.high for r in weekly_rows]
        w_lows = [r.low for r in weekly_rows]
        w_closes = [r.close for r in weekly_rows]
        _, _, weekly_j_vals = calc_kdj(w_highs, w_lows, w_closes)
        current_weekly_j = weekly_j_vals[-1]
        weekly_j_percentile = _calc_j_percentile(weekly_j_vals, current_weekly_j)

    # 日线分位
    daily_j_percentile = _calc_j_percentile(daily_j_vals, current_daily_j)

    # 牛熊转换检测
    bb_result = _calc_bull_bear_signal(weekly_rows, config)

    # ★ 黄白线计算
    yw_cfg = config.get("yellow_white", {})
    yw_enabled = yw_cfg.get("enabled", True)

    zxdq_value = None
    zxdkx_value = None
    yellow_white_status = ""  # "above" / "below" / ""

    if yw_enabled and len(rows) >= 114:
        import pandas as pd
        df_kline = pd.DataFrame([{
            "close": r.close,
            "open": r.open,
            "high": r.high,
            "low": r.low,
        } for r in rows])
        zxdq, zxdkx = compute_zx_lines(
            df_kline,
            m1=yw_cfg.get("zxdkx_m1", 14),
            m2=yw_cfg.get("zxdkx_m2", 28),
            m3=yw_cfg.get("zxdkx_m3", 57),
            m4=yw_cfg.get("zxdkx_m4", 114),
            zxdq_span=yw_cfg.get("zxdq_span", 10),
        )
        current_zxdq = zxdq.iloc[-1]
        current_zxdkx = zxdkx.iloc[-1]
        zxdq_value = round(float(current_zxdq), 2)
        zxdkx_value = round(float(current_zxdkx), 2)
        yellow_white_status = "above" if current_zxdq > current_zxdkx else "below"
    elif yw_enabled:
        logger.debug("%s 数据不足（需>=114根，实际%d），跳过黄白线计算",
                     code, len(rows))

    # KDJ 阈值判定（保留原始 KDJ 告警级别用于参考）
    thresholds = config.get("thresholds", {})
    weekly_j_threshold = thresholds.get("weekly_j", 0)
    daily_j_threshold = thresholds.get("daily_j", 0)
    use_percentile = thresholds.get("use_percentile", False)
    percentile_threshold = thresholds.get("percentile_threshold", 5)

    weekly_triggered = current_weekly_j < weekly_j_threshold
    daily_triggered = current_daily_j < daily_j_threshold

    if use_percentile:
        if weekly_j_percentile is not None and weekly_j_percentile < percentile_threshold:
            weekly_triggered = True
        if daily_j_percentile is not None and daily_j_percentile < percentile_threshold:
            daily_triggered = True

    if weekly_triggered and daily_triggered:
        kdj_alert_level = "orange"
    elif weekly_triggered:
        kdj_alert_level = "yellow"
    else:
        kdj_alert_level = "none"

    # ★ 黄白线修正：白线<黄线时标记为不适合B1（无论KDJ是否触发）
    if yellow_white_status == "below":
        if kdj_alert_level in ("orange", "yellow", "none"):
            kdj_alert_level = "grey"
            logger.debug("%s 白线(%.2f)<黄线(%.2f), 标记为grey（不适合B1）",
                         code, zxdq_value, zxdkx_value)

    # 牛熊信号优先级高于 KDJ 告警（含修正后的grey）
    bb_signal = bb_result.get("bull_bear_signal")
    if bb_signal == "bear_to_bull":
        alert_level = "blue"
    elif bb_signal == "bull_to_bear":
        alert_level = "purple"
    else:
        alert_level = kdj_alert_level

    return {
        "code": code,
        "name": pool_name,
        "close_price": rows[-1].close,
        "weekly_j": round(current_weekly_j, 2),
        "daily_j": round(current_daily_j, 2),
        "alert_level": alert_level,
        "kdj_alert_level": kdj_alert_level,
        "weekly_j_percentile": weekly_j_percentile,
        "daily_j_percentile": daily_j_percentile,
        "ma27_value": bb_result.get("ma27_value"),
        "ma47_value": bb_result.get("ma47_value"),
        "bull_bear_signal": bb_result.get("bull_bear_signal"),
        "bull_bear_desc": bb_result.get("bull_bear_desc", ""),
        "zxdq_value": zxdq_value,
        "zxdkx_value": zxdkx_value,
        "yellow_white_status": yellow_white_status,
    }


def run_weekly_invest_cycle(config: dict) -> dict:
    """执行一次完整的周线定投监控循环。

    流程: 读池 → 获取数据 → 计算KDJ → 判定告警 → 保存 → 通知
    """
    from pipeline.data_source import create_source

    # 1. 读取定投池
    db_path = Path(config.get("database", {}).get("path", ""))
    if not db_path.is_absolute():
        db_path = _PROJECT_ROOT / db_path

    with WeeklyInvestDB(db_path) as db:
        pool_stocks = db.list_pool_stocks()

    if not pool_stocks:
        logger.info("定投池为空，跳过监控")
        return {"status": "empty", "orange_count": 0, "yellow_count": 0}

    logger.info("定投池: %d 只标的", len(pool_stocks))

    # 2. 初始化数据源（使用全局配置）
    from pipeline.data_source import create_source_from_global_config
    source = create_source_from_global_config()

    # 3. 逐只处理
    code_name_map = {s["code"]: s["name"] for s in pool_stocks}
    results = []
    for stock in pool_stocks:
        code = stock["code"]
        name = stock["name"]
        logger.debug("处理 %s %s", code, name)
        result = _fetch_and_calc(code, source, config, pool_name=name)
        if result is not None:
            results.append(result)

    if not results:
        logger.warning("所有标的均无有效数据")
        with WeeklyInvestDB(db_path) as db:
            db.create_wi_monitor_run(
                pool_size=len(pool_stocks),
                config=config,
                summary={"orange_count": 0, "yellow_count": 0},
                status="no_data",
                error_msg="所有标的均无有效数据",
            )
        return {"status": "no_data", "orange_count": 0, "yellow_count": 0}

    # 4. 统计告警
    triggered = [r for r in results if r["alert_level"] != "none"]
    orange_count = sum(1 for r in results if r["alert_level"] == "orange")
    yellow_count = sum(1 for r in results if r["alert_level"] == "yellow")
    blue_count = sum(1 for r in results if r["alert_level"] == "blue")
    purple_count = sum(1 for r in results if r["alert_level"] == "purple")
    grey_count = sum(1 for r in results if r["alert_level"] == "grey")

    # 5. 保存到数据库
    summary = {
        "orange_count": orange_count,
        "yellow_count": yellow_count,
        "blue_count": blue_count,
        "purple_count": purple_count,
        "grey_count": grey_count,
        "total_count": len(results),
    }
    with WeeklyInvestDB(db_path) as db:
        run_id = db.create_wi_monitor_run(
            pool_size=len(pool_stocks),
            config=config,
            summary=summary,
        )
        db.save_wi_monitor_results(run_id, results)
        # 保存触发信号（orange/yellow/blue/purple/grey）
        triggered_results = [r for r in results if r.get("alert_level") in ("orange", "yellow", "blue", "purple", "grey")]
        if triggered_results:
            db.save_triggered_signals(run_id, triggered_results)
            logger.info("保存 %d 条触发信号", len(triggered_results))
        logger.info("运行记录: run_id=%d, 保存 %d 条结果", run_id, len(results))

    # 6. 发送通知
    if triggered:
        _send_notifications(config, run_id, triggered, len(results), db_path)

    logger.info("监控完成！橙色=%d, 黄色=%d, 蓝色=%d, 紫色=%d, 灰色=%d, 共=%d/%d",
                orange_count, yellow_count, blue_count, purple_count, grey_count, len(triggered), len(results))

    return {
        "status": "success",
        "run_id": run_id,
        "pool_size": len(pool_stocks),
        "orange_count": orange_count,
        "yellow_count": yellow_count,
        "blue_count": blue_count,
        "purple_count": purple_count,
        "grey_count": grey_count,
        "triggered_count": len(triggered),
    }


def _format_notification(triggered: list[dict], total_count: int) -> tuple[str, str]:
    """格式化通知标题和内容（Markdown格式）。"""
    from datetime import datetime
    now = datetime.now().strftime("%Y-%m-%d %H:%M")

    title = f"周线定投监控报告 ({now})"

    orange = [t for t in triggered if t["alert_level"] == "orange"]
    yellow = [t for t in triggered if t["alert_level"] == "yellow"]
    blue = [t for t in triggered if t["alert_level"] == "blue"]
    purple = [t for t in triggered if t["alert_level"] == "purple"]
    grey = [t for t in triggered if t["alert_level"] == "grey"]

    lines = [
        f"> 触发 **{len(triggered)}** 只 | 总池 **{total_count}** 只",
        "",
    ]

    def _table(stocks: list[dict], header: str) -> None:
        if not stocks:
            return
        lines.append(f"### {header}")
        has_yw = any(s.get("zxdq_value") is not None for s in stocks)
        has_ma = any(s.get("ma27_value") is not None for s in stocks)
        if has_yw:
            lines.append("| 代码 | 名称 | 收盘 | 白线 | 黄线 | 黄白状态 | 周线J | 日线J |")
            lines.append("|------|------|------|------|------|----------|-------|-------|")
            for s in stocks:
                zxdq = f"{s['zxdq_value']:.2f}" if s.get('zxdq_value') is not None else "-"
                zxdkx = f"{s['zxdkx_value']:.2f}" if s.get('zxdkx_value') is not None else "-"
                yw_status = "白线>黄线" if s.get("yellow_white_status") == "above" else "白线<黄线" if s.get("yellow_white_status") == "below" else "-"
                lines.append(
                    f"| {s['code']} | {s.get('name', '')} | "
                    f"{s['close_price']:.2f} | {zxdq} | {zxdkx} | {yw_status} | "
                    f"{s['weekly_j']:.1f} | {s['daily_j']:.1f} |"
                )
        elif has_ma:
            lines.append("| 代码 | 名称 | 收盘 | 周线J | 日线J | MA27 | MA47 | 信号描述 |")
            lines.append("|------|------|------|-------|-------|------|------|----------|")
            for s in stocks:
                ma27 = f"{s['ma27_value']:.2f}" if s.get('ma27_value') is not None else "-"
                ma47 = f"{s['ma47_value']:.2f}" if s.get('ma47_value') is not None else "-"
                desc = s.get('bull_bear_desc', '')
                lines.append(
                    f"| {s['code']} | {s.get('name', '')} | "
                    f"{s['close_price']:.2f} | {s['weekly_j']:.1f} | "
                    f"{s['daily_j']:.1f} | {ma27} | {ma47} | {desc} |"
                )
        else:
            lines.append("| 代码 | 名称 | 收盘 | 周线J | 日线J |")
            lines.append("|------|------|------|-------|-------|")
            for s in stocks:
                lines.append(
                    f"| {s['code']} | {s.get('name', '')} | "
                    f"{s['close_price']:.2f} | {s['weekly_j']:.1f} | "
                    f"{s['daily_j']:.1f} |"
                )
        lines.append("")

    _table(orange, "橙色强信号（周线+日线J均触发）")
    _table(yellow, "黄色弱信号（仅周线J触发）")
    _table(blue, "蓝色熊转牛（周线收盘上穿MA47）")
    _table(purple, "紫色牛转熊（周线收盘下穿MA27）")
    _table(grey, "灰色白线下行（白线<黄线，不适合B1）")

    return title, "\n".join(lines)


def _send_notifications(config: dict, run_id: int,
                        triggered: list[dict], total_count: int,
                        db_path: Path) -> None:
    """格式化并发送通知。"""
    notifier = NotifierFactory.create(config)
    if not notifier.enabled_channels:
        logger.info("无启用的通知渠道，跳过通知")
        with WeeklyInvestDB(db_path) as db:
            db.mark_triggered(run_id, [t["code"] for t in triggered])
        return

    title, content = _format_notification(triggered, total_count)
    results = notifier.send_all(title, content)

    # 记录通知日志
    with WeeklyInvestDB(db_path) as db:
        db.mark_triggered(run_id, [t["code"] for t in triggered])
        db.update_wi_monitor_run(
            run_id,
            orange_count=sum(1 for t in triggered if t["alert_level"] == "orange"),
            yellow_count=sum(1 for t in triggered if t["alert_level"] == "yellow"),
            blue_count=sum(1 for t in triggered if t["alert_level"] == "blue"),
            purple_count=sum(1 for t in triggered if t["alert_level"] == "purple"),
            grey_count=sum(1 for t in triggered if t["alert_level"] == "grey"),
        )
        for ch_name, success in results.items():
            db.save_notify_log(
                run_id=run_id,
                channel="unknown",
                channel_name=ch_name,
                title=title,
                content_summary=content[:200],
                success=success,
            )

    success_count = sum(1 for v in results.values() if v)
    logger.info("通知发送: %d/%d 渠道成功", success_count, len(results))


# ── CLI ──────────────────────────────────────────────────

def main():
    import argparse
    parser = argparse.ArgumentParser(description="周线定投监控")
    subparsers = parser.add_subparsers(dest="command")

    # pool
    pool_parser = subparsers.add_parser("pool", help="标的池管理")
    pool_sub = pool_parser.add_subparsers(dest="pool_action")

    pool_add = pool_sub.add_parser("add", help="添加标的")
    pool_add.add_argument("code", help="标的代码")
    pool_add.add_argument("name", nargs="?", default="", help="标的名称")
    pool_add.set_defaults(func=lambda a: _cmd_pool_add(a))

    pool_remove = pool_sub.add_parser("remove", help="移除标的")
    pool_remove.add_argument("code", help="标的代码")
    pool_remove.set_defaults(func=lambda a: _cmd_pool_remove(a))

    pool_list = pool_sub.add_parser("list", help="列出标的")
    pool_list.set_defaults(func=lambda a: _cmd_pool_list())

    # run
    run_parser = subparsers.add_parser("run", help="执行一次监控")
    run_parser.add_argument("--config", type=Path, help="配置文件路径")
    run_parser.set_defaults(func=lambda a: _cmd_run(a))

    args = parser.parse_args()
    if not args.command:
        parser.print_help()
        return
    if hasattr(args, "func"):
        args.func(args)
    else:
        parser.parse_args([args.command, "--help"])


def _cmd_pool_add(args) -> None:
    with WeeklyInvestDB() as db:
        db.add_pool_stock(args.code, args.name or "")
        print(f"已添加: {args.code} {args.name or ''}")


def _cmd_pool_remove(args) -> None:
    with WeeklyInvestDB() as db:
        if db.remove_pool_stock(args.code):
            print(f"已移除: {args.code}")
        else:
            print(f"未找到: {args.code}")


def _cmd_pool_list() -> None:
    with WeeklyInvestDB() as db:
        stocks = db.list_pool_stocks()
    if not stocks:
        print("定投池为空")
        return
    print(f"共 {len(stocks)} 只标的：")
    print("-" * 50)
    for s in stocks:
        tags = f" [{s['tags']}]" if s["tags"] else ""
        print(f"  {s['code']}  {s['name']}{tags}")


def _cmd_run(args) -> None:
    config = _load_config(getattr(args, "config", None))
    result = run_weekly_invest_cycle(config)
    if result.get("status") == "failed":
        sys.exit(1)


if __name__ == "__main__":
    main()
