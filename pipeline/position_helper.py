# -*- coding: utf-8 -*-
"""
Stock_rater 持仓助手模块

功能：
  - 持仓池管理（增删查）
  - 知行线计算（zxdq白线、zxdkx黄线）
  - 重仓短线：DD止损检测、涨幅减仓提醒
  - 分仓波段：白线跌破预警、黄线跌破确认
  - K线形态辅助分析（锤头、看涨吞噬、射击之星、看跌吞噬）
  - 交易记录管理（买入/卖出、清仓复盘）
  - 定时分析 + 通知

用法：
  python -m pipeline.position_helper run
  python -m pipeline.position_helper pool add 000423 --name "东阿阿胶" --shares 1000 --avg-cost 35.5 --hold-type heavy
  python -m pipeline.position_helper trans add 000423 --type buy --price 36.0 --shares 500 --date 2024-01-15
"""
from __future__ import annotations

import logging
import sys
from datetime import date, datetime
from pathlib import Path

if __name__ == "__main__" and __package__ is None:
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import yaml

import pandas as pd

from pipeline.position_helper_db import PositionHelperDB
from pipeline.notify.factory import NotifierFactory

_PROJECT_ROOT = Path(__file__).resolve().parent.parent
_DEFAULT_CONFIG_PATH = _PROJECT_ROOT / "config" / "position_helper.yaml"

logger = logging.getLogger(__name__)


# ── 知行线计算 ────────────────────────────────────────────

def compute_zx_lines(
    df: pd.DataFrame,
    m1: int = 14, m2: int = 28, m3: int = 57, m4: int = 114,
    zxdq_span: int = 10,
) -> tuple[pd.Series, pd.Series]:
    """计算知行线指标。

    Args:
        df: K线数据，需包含close列
        m1, m2, m3, m4: 黄线(zxdkx)的MA周期
        zxdq_span: 白线(zxdq)的EMA周期

    Returns:
        (zxdq, zxdkx): 白线序列和黄线序列
    """
    close = df["close"].astype(float)

    # 白线：双指数移动平均
    zxdq = (
        close.ewm(span=zxdq_span, adjust=False).mean()
        .ewm(span=zxdq_span, adjust=False).mean()
    )

    # 黄线：四均线平均
    zxdkx = (
        close.rolling(m1, min_periods=m1).mean()
        + close.rolling(m2, min_periods=m2).mean()
        + close.rolling(m3, min_periods=m3).mean()
        + close.rolling(m4, min_periods=m4).mean()
    ) / 4.0

    return zxdq, zxdkx


# ── 检测函数 ───────────────────────────────────────────────

def check_dd_stop_loss(df: pd.DataFrame) -> bool:
    """滴滴战法止损检测：收盘价跌破前一根K线低点。

    Args:
        df: K线数据，需包含close和low列

    Returns:
        True表示触发止损
    """
    if len(df) < 2:
        return False

    today_close = df.iloc[-1]["close"]
    yesterday_low = df.iloc[-2]["low"]

    return today_close < yesterday_low


def check_profit_take(current_price: float, avg_cost: float,
                      threshold: float) -> bool:
    """涨幅减仓检测。

    Args:
        current_price: 当前价格
        avg_cost: 平均成本价
        threshold: 涨幅阈值（百分比）

    Returns:
        True表示达到减仓条件
    """
    if avg_cost <= 0:
        return False
    change_pct = (current_price - avg_cost) / avg_cost * 100
    return change_pct >= threshold


def check_below_zxdq(close: float, zxdq: float) -> bool:
    """检测收盘价是否跌破白线。

    Args:
        close: 收盘价
        zxdq: 白线值

    Returns:
        True表示跌破白线
    """
    return close < zxdq


def check_below_zxdkx_confirm(
    closes: pd.Series | list, zxdkx: pd.Series | list, confirm_bars: int = 2
) -> tuple[bool, int]:
    """检测是否跌破黄线且连续N根不收回。

    Args:
        closes: 收盘价序列
        zxdkx: 黄线值序列
        confirm_bars: 确认根数

    Returns:
        (is_confirmed, below_count): 是否确认, 跌破根数
    """
    if len(closes) < confirm_bars:
        return False, 0

    below_count = 0
    for i in range(-confirm_bars, 0):
        if closes[i] < zxdkx[i]:
            below_count += 1

    is_confirmed = below_count >= confirm_bars
    return is_confirmed, below_count


def detect_candlestick_patterns(df: pd.DataFrame) -> list[str]:
    """检测K线形态。

    Returns:
        检测到的形态列表
    """
    if len(df) < 2:
        return []

    patterns = []

    # 获取最新两根K线
    curr = df.iloc[-1]
    prev = df.iloc[-2]

    # 计算K线属性
    curr_body = abs(float(curr["close"]) - float(curr["open"]))
    curr_upper_shadow = float(curr["high"]) - max(float(curr["open"]), float(curr["close"]))
    curr_lower_shadow = min(float(curr["open"]), float(curr["close"])) - float(curr["low"])
    curr_range = float(curr["high"]) - float(curr["low"])
    curr_is_green = float(curr["close"]) > float(curr["open"])

    prev_body = abs(float(prev["close"]) - float(prev["open"]))
    prev_is_green = float(prev["close"]) > float(prev["open"])

    if curr_range == 0:
        return patterns

    body_ratio = curr_body / curr_range

    # ── 单根K线形态 ──

    # 十字星 Doji（趋势翻转信号，B1看多）
    if body_ratio < 0.1:
        # 蜻蜓十字：下影线长，上影线极短
        if curr_lower_shadow / curr_range > 0.6 and curr_upper_shadow / curr_range < 0.1:
            patterns.append("蜻蜓十字(看涨)")
        # 墓碑十字：上影线长，下影线极短
        elif curr_upper_shadow / curr_range > 0.6 and curr_lower_shadow / curr_range < 0.1:
            patterns.append("墓碑十字(看跌)")
        else:
            patterns.append("十字星(翻转)")

    # 锤头 Hammer (看涨)
    if (
        curr_lower_shadow >= 2 * curr_body
        and curr_upper_shadow / curr_range < 0.15
        and curr_is_green
        and (float(curr["close"]) - float(curr["low"])) / curr_range > 0.6
    ):
        patterns.append("锤头(看涨)")

    # 倒锤头 Inverted Hammer (看涨)
    if (
        curr_upper_shadow >= 2 * curr_body
        and curr_lower_shadow / curr_range < 0.15
        and curr_is_green
    ):
        patterns.append("倒锤头(看涨)")

    # 射击之星 Shooting Star (看跌)
    if (
        curr_upper_shadow >= 2 * curr_body
        and curr_lower_shadow / curr_range < 0.15
        and not curr_is_green
        and (float(curr["high"]) - float(curr["close"])) / curr_range > 0.6
    ):
        patterns.append("射击之星(看跌)")

    # 上吊线 Hanging Man (看跌)
    if (
        curr_lower_shadow >= 2 * curr_body
        and curr_upper_shadow / curr_range < 0.15
        and not curr_is_green
    ):
        patterns.append("上吊线(看跌)")

    # ── 两根K线组合形态 ──

    # 看涨吞噬 Bullish Engulfing
    if (
        not prev_is_green
        and curr_is_green
        and curr_body > prev_body
        and float(curr["close"]) > float(prev["open"])
        and float(curr["open"]) < float(prev["close"])
    ):
        patterns.append("看涨吞噬")

    # 看跌吞噬 Bearish Engulfing
    if (
        prev_is_green
        and not curr_is_green
        and curr_body > prev_body
        and float(curr["close"]) < float(prev["open"])
        and float(curr["open"]) > float(prev["close"])
    ):
        patterns.append("看跌吞噬")

    # 刺透形态 Piercing Line (看涨)
    if (
        not prev_is_green
        and curr_is_green
        and float(curr["open"]) < float(prev["low"])
        and float(curr["close"]) > (float(prev["open"]) + float(prev["close"])) / 2
        and float(curr["close"]) < float(prev["open"])
    ):
        patterns.append("刺透形态(看涨)")

    # 乌云盖顶 Dark Cloud Cover (看跌)
    if (
        prev_is_green
        and not curr_is_green
        and float(curr["open"]) > float(prev["high"])
        and float(curr["close"]) < (float(prev["open"]) + float(prev["close"])) / 2
        and float(curr["close"]) > float(prev["open"])
    ):
        patterns.append("乌云盖顶(看跌)")

    return patterns


# ── 趋势状态判断 ───────────────────────────────────────────────

def detect_trend_status(df: pd.DataFrame, period: int = 5) -> str:
    """基于近期K线收盘价判断短期趋势状态。

    K线形态属于短线操作，使用近期3-7天收盘价判断趋势。

    Args:
        df: K线数据 DataFrame，需包含 close 列
        period: 回看天数，默认5天

    Returns:
        "uptrend" — 近期收盘价整体上行
        "downtrend" — 近期收盘价整体下行
        "consolidation" — 震荡
    """
    if len(df) < period:
        return "consolidation"

    close = df["close"].astype(float).iloc[-period:].values

    # 近期涨跌幅
    total_change = (close[-1] - close[0]) / close[0] * 100 if close[0] != 0 else 0.0

    if total_change > 0.5:
        return "uptrend"
    elif total_change < -0.5:
        return "downtrend"
    return "consolidation"


# ── K线形态建议映射 ─────────────────────────────────────────────

# K线形态建议映射表（详细描述）
# 格式: pattern_name: (trend_up_action, trend_up_detail, trend_down_action, trend_down_detail)
_PATTERN_SUGGESTION_MAP = {
    "十字星(翻转)": (
        "拿信", "趋势向上，看涨翻转，拿住",
        "观察", "等待趋势反转信号",
    ),
    "蜻蜓十字(看涨)": (
        "拿信", "趋势涨+看涨翻转，放大利润",
        "拿信", "强力反转信号，看涨",
    ),
    "墓碑十字(看跌)": (
        "清仓", "趋势涨+看跌翻转，及时止盈",
        "清仓", "强力看跌信号，止损",
    ),
    "锤头(看涨)": (
        "拿信", "趋势涨+看涨翻转，放大利润",
        "拿信", "反转信号，看涨",
    ),
    "倒锤头(看涨)": (
        "清仓", "趋势涨但上影线长，谨防回调",
        "观察", "下跌趋势中，等待确认",
    ),
    "射击之星(看跌)": (
        "部分止盈", "趋势涨末端，锁定利润",
        "观察", "等待趋势反转",
    ),
    "上吊线(看跌)": (
        "部分止盈", "趋势涨末端，锁定利润",
        "观察", "等待趋势反转",
    ),
    "看涨吞噬": (
        "拿信", "趋势涨+看涨翻转，放大利润",
        "拿信", "强力反转信号，看涨",
    ),
    "看跌吞噬": (
        "部分止盈", "趋势涨末端，锁定利润",
        "观察", "等待趋势反转",
    ),
    "刺透形态(看涨)": (
        "拿信", "趋势涨+看涨翻转，放大利润",
        "拿信", "强力反转信号，看涨",
    ),
    "乌云盖顶(看跌)": (
        "部分止盈", "趋势涨末端，锁定利润",
        "清仓", "强力看跌信号，止损",
    ),
}


def get_pattern_suggestion(
    patterns: list[str],
    trend_status: str,
    is_profit: bool
) -> str | None:
    """根据趋势状态和K线形态，返回操作建议。

    Args:
        patterns: detect_candlestick_patterns() 返回的形态列表
        trend_status: "uptrend" / "downtrend" / "consolidation"
        is_profit: 当前是否盈利（用于十字星翻转的判断）

    Returns:
        建议字符串，格式 "操作 - 详情"，或 None（无形态时）
    """
    if not patterns:
        return None

    is_up = trend_status == "uptrend"
    # 操作优先级: 清仓 > 部分止损 > 部分止盈 > 观察 > 拿信
    _priority = {"拿信": 1, "观察": 2, "部分止盈": 3, "部分止损": 4, "清仓": 5}

    best_action = None
    best_detail = None

    for pattern in patterns:
        mapping = _PATTERN_SUGGESTION_MAP.get(pattern)
        if mapping is None:
            continue

        if is_up:
            action, detail = mapping[0], mapping[1]
        else:
            action, detail = mapping[2], mapping[3]

        if best_action is None or _priority.get(action, 0) > _priority.get(best_action, 0):
            best_action = action
            best_detail = detail

    if best_action is None:
        return None

    return f"{best_action} - {best_detail}"


# ── 砖型图趋势计算 ──────────────────────────────────────────

def _compute_brick_trend(
    df: pd.DataFrame,
    buy_date: str | None,
    current_price: float,
) -> tuple[str, str, list[str]]:
    """计算砖型趋势序列并生成对应建议。

    Args:
        df: K线数据（含 high/low/close）
        buy_date: 买入日期 YYYY-MM-DD，None 则跳过
        current_price: 当前实时价格（用于判断今日砖色）

    Returns:
        (brick_trend_text, brick_suggestion, brick_colors)
        brick_trend_text: 中文色块序列 "红红红绿"
        brick_suggestion: 四块砖理论操作建议文本
        brick_colors: ["R","R","R","G","G"] 格式
    """
    from pipeline.brick_indicator import compute_brick_chart

    if df is None or df.empty or not buy_date:
        return "", "", []

    # 1. 计算砖型图
    brick = compute_brick_chart(df)
    if brick is None or brick.isna().all():
        return "", "", []

    # 2. 定位买入日期在K线数据中的位置
    #    index 可能是整数（RangeIndex），需用 date 列定位
    try:
        bd = pd.Timestamp(buy_date)
        if "date" in df.columns:
            # 找到 >= buy_date 的第一行索引
            date_mask = df["date"] >= bd
            if not date_mask.any():
                logger.debug("买入日期 %s 超出K线范围（date列）", buy_date)
                return "", "", []
            buy_idx = date_mask.values.argmax()
        else:
            # 回退：用 index 查找（仅当 index 是 DatetimeIndex 时有效）
            mask = df.index >= bd
            if not mask.any():
                logger.debug("买入日期 %s 超出K线范围（index）", buy_date)
                return "", "", []
            buy_idx = mask.argmax()
    except Exception as e:
        logger.debug("无法解析买入日期 %s: %s", buy_date, e)
        return "", "", []

    # 3. 确定窗口：买入日前4天到最新数据
    start_idx = max(0, buy_idx - 4)

    # 4. 提取窗口砖色
    recent_brick = brick.iloc[start_idx:]
    brick_colors = ["R" if v > 0 else "G" for v in recent_brick]
    if not brick_colors:
        return "", "", []

    # 5. 用实时价格更新今日砖色（仅限交易日盘中）
    #    砖型基于前一日数据计算，今日砖色用实时价 vs 昨收盘重判
    #    BUG-00020 修复：仅在最后一行数据对应今日时才覆盖
    last_row_date = pd.Timestamp(df.iloc[-1]["date"]).normalize()
    today = pd.Timestamp.now().normalize()
    if last_row_date == today:
        prev_close = float(df.iloc[-1]["close"])
        brick_colors[-1] = "R" if current_price >= prev_close else "G"
    # 否则：保留来自 compute_brick_chart() 的计算砖块颜色

    # 6. 格式化趋势文本
    color_map = {"R": "红", "G": "绿"}
    trend_text = "".join(color_map[c] for c in brick_colors)

    # 7. 分离买入前和买入后的砖块
    buy_offset = buy_idx - start_idx
    pre_buy = brick_colors[:buy_offset]
    post_buy = brick_colors[buy_offset:]

    # 8. 生成建议
    suggestion = _brick_suggestion_from_trend(pre_buy, post_buy)

    return trend_text, suggestion, brick_colors


def _brick_suggestion_from_trend(pre_buy: list[str],
                                  post_buy: list[str]) -> str:
    """根据砖色序列生成操作建议（四块砖规则表）。

    规则优先级:
        红翻绿(有红后有绿) > 持续绿(从未红过) > 数红砖(1~5+)

    Args:
        pre_buy:  买入日前最多4天的砖色
        post_buy: 买入日至今（含当日）的砖色

    Returns:
        建议文本
    """
    if not post_buy:
        return ""

    post_len = len(post_buy)
    last_color = post_buy[-1]

    # 从尾部计算连续红砖数
    trailing_red = 0
    for c in reversed(post_buy):
        if c == "R":
            trailing_red += 1
        else:
            break

    # 买入后是否出现过红砖
    has_any_red_post_buy = any(c == "R" for c in post_buy)

    # --- 规则匹配（优先级从高到低）---

    # A: 红翻绿（之前有红，今日变绿）
    if last_color == "G" and has_any_red_post_buy:
        has_4red_before = post_len >= 5 and all(c == "R" for c in post_buy[-6:-1]) if post_len >= 6 else False
        if has_4red_before:
            return "🔴 4红翻绿，双重信号共振，坚决卖出"
        return "🔴 红翻绿，建议卖出（满足四块砖卖出条件）"

    # B: 买入后从未红过（一直绿）
    if last_color == "G" and not has_any_red_post_buy:
        return "🔴 买入后持续绿砖，未企稳，建议止损"

    # C: 数红砖
    total_pre_red = sum(1 for c in pre_buy if c == "R")
    total_red = trailing_red + total_pre_red

    if trailing_red >= 5:
        return "持有（四天之后又四天，延续趋势，保持警惕）"
    elif trailing_red == 4:
        if total_red >= 6:
            return "⚠️ 连续上涨已达4砖且累计涨幅大，建议减仓"
        return "⚠️ 第4块红砖，建议卖一半锁定利润"
    elif trailing_red == 3:
        return "持有，接近变盘窗口（第4天警惕）"
    elif trailing_red == 2:
        if total_pre_red >= 4:
            return "⚠️ 买入前已有多连红，累计涨幅较大，建议提前警惕"
        return "持有"
    elif trailing_red == 1:
        if total_pre_red >= 4:
            return "⚠️ 买入前已有多连红，累计涨幅较大，建议提前警惕"
        if pre_buy and all(c == "G" for c in pre_buy):
            return "持有（N型反转初期，放心持有）"
        return "持有"
    else:
        return ""


# ── 数据获取与处理 ───────────────────────────────────────────

def _fetch_and_analyze(code: str, position: dict, source, config: dict) -> dict | None:
    """获取单只持仓的K线数据，执行所有检测。

    Returns:
        dict with keys: code, name, shares, avg_cost, current_price, change_pct,
                        market_value, profit_loss, hold_type, zxdq, zxdkx,
                        dd_stop_loss, profit_take_alert, below_zxdq, below_zxdkx,
                        zxdkx_confirm_bars, candle_patterns, trend_status,
                        pattern_suggestion, alert_level, alert_reason,
                        action_suggestion
        或 None（数据不足时）
    """
    from pipeline.data_source import KLineSource

    fetch_cfg = config.get("fetch", {})
    start = str(fetch_cfg.get("start", "20240101"))
    end = str(fetch_cfg.get("end", "today"))
    if end.lower() == "today":
        end = date.today().strftime("%Y%m%d")

    # 获取K线数据
    try:
        if isinstance(source, KLineSource):
            df = source.fetch_kline(code, start, end)
        else:
            df = source
    except Exception as e:
        logger.warning("获取 %s K线失败: %s", code, e)
        return None

    if df is None or df.empty or len(df) < 120:
        logger.debug("%s 数据不足（需>=120根K线用于MA114，实际%d），跳过",
                     code, len(df) if df is not None else 0)
        return None

    # 计算知行线
    zxdq, zxdkx = compute_zx_lines(df)

    # 获取最新值
    latest = df.iloc[-1]
    current_price = float(latest["close"])
    shares = position.get("shares", 0)
    avg_cost = position.get("avg_cost", 0.0)
    hold_type = position.get("hold_type", "heavy")
    name = position.get("name", "")
    buy_date = position.get("buy_date", "")

    # 计算盈亏
    change_pct = 0.0
    market_value = current_price * shares
    profit_loss = 0.0
    if avg_cost > 0:
        change_pct = (current_price - avg_cost) / avg_cost * 100
        profit_loss = (current_price - avg_cost) * shares

    # 初始化结果
    result = {
        "code": code,
        "name": name,
        "shares": shares,
        "avg_cost": avg_cost,
        "current_price": current_price,
        "change_pct": round(change_pct, 2),
        "market_value": round(market_value, 2),
        "profit_loss": round(profit_loss, 2),
        "hold_type": hold_type,
        "zxdq": round(zxdq.iloc[-1], 2) if len(zxdq) > 0 else 0.0,
        "zxdkx": round(zxdkx.iloc[-1], 2) if len(zxdkx) > 0 else 0.0,
        "dd_stop_loss": 0,
        "profit_take_alert": 0,
        "below_zxdq": 0,
        "below_zxdkx": 0,
        "zxdkx_confirm_bars": 0,
        "candle_patterns": "",
        "trend_status": "consolidation",
        "pattern_suggestion": "",
        "brick_trend": "",
        "brick_suggestion": "",
        "alert_level": "none",
        "alert_reason": "",
        "action_suggestion": "",
    }

    # K线形态分析（所有持仓）
    patterns = []
    if config.get("candlestick", {}).get("enabled", True):
        patterns = detect_candlestick_patterns(df)
        if patterns:
            result["candle_patterns"] = ", ".join(patterns)

    # 趋势状态检测
    trend_status = detect_trend_status(df)
    result["trend_status"] = trend_status

    alert_reasons = []
    suggestions = []

    # 按持仓方式执行差异化检测
    if hold_type == "heavy":
        # 重仓短线检测
        heavy_cfg = config.get("heavy_position", {})

        # DD止损
        if check_dd_stop_loss(df):
            result["dd_stop_loss"] = 1
            alert_reasons.append("DD止损触发")
            suggestions.append("[知行线] 立即止损卖出")

        # 涨幅减仓（使用波动票阈值，简单起见）
        threshold = heavy_cfg.get("profit_threshold_volatile", 7.0)
        if check_profit_take(current_price, avg_cost, threshold):
            result["profit_take_alert"] = 1
            alert_reasons.append(f"涨幅达{threshold:.1f}%")
            suggestions.append("[知行线] 可考虑减仓")

    elif hold_type == "wave":
        # 分仓波段检测
        wave_cfg = config.get("wave_position", {})

        # 白线跌破
        if check_below_zxdq(current_price, result["zxdq"]):
            result["below_zxdq"] = 1
            alert_reasons.append("跌破白线")
            suggestions.append("[知行线] 警惕，可考虑减仓")

        # 黄线跌破确认
        confirm_bars = wave_cfg.get("confirm_bars", 2)
        is_confirmed, below_count = check_below_zxdkx_confirm(
            df["close"].values, zxdkx.values, confirm_bars
        )
        if is_confirmed:
            result["below_zxdkx"] = 1
            result["zxdkx_confirm_bars"] = below_count
            alert_reasons.append(f"跌破黄线{below_count}根")
            suggestions.append("[知行线] 建议减仓或清仓")

    # K线形态建议（所有持仓通用）
    if patterns:
        is_profit = current_price > avg_cost if avg_cost > 0 else False
        suggestion = get_pattern_suggestion(patterns, trend_status, is_profit)
        if suggestion:
            result["pattern_suggestion"] = suggestion
            suggestions.append(f"[K线] {suggestion}")

    # 砖型图趋势计算
    trend_text = ""
    b_suggestion = ""
    if config.get("brick_chart", {}).get("enabled", True):
        trend_text, b_suggestion, _ = _compute_brick_trend(df, buy_date, current_price)
        result["brick_trend"] = trend_text
        result["brick_suggestion"] = b_suggestion

    # 砖型建议导致的告警级别提升（仅升不降）
    if b_suggestion:
        _b_priority = {"none": 0, "info": 1, "warning": 2, "urgent": 3}
        current_level = _b_priority.get(result["alert_level"], 0)
        if any(kw in b_suggestion for kw in ["坚决卖出", "立刻卖出", "立刻止损"]):
            if current_level < 3:
                result["alert_level"] = "urgent"
                alert_reasons.append("砖型信号: " + b_suggestion)
        elif "卖出" in b_suggestion:
            if current_level < 2:
                result["alert_level"] = "warning"
                alert_reasons.append("砖型信号: " + b_suggestion)
        elif "警惕" in b_suggestion:
            if current_level < 1:
                result["alert_level"] = "info"
                alert_reasons.append("砖型: " + b_suggestion)

    # 综合告警级别
    if result["dd_stop_loss"] or result["below_zxdkx"]:
        result["alert_level"] = "urgent"
    elif result["below_zxdq"]:
        result["alert_level"] = "warning"
    elif result["profit_take_alert"]:
        result["alert_level"] = "info"

    if alert_reasons:
        result["alert_reason"] = "; ".join(alert_reasons)
    if suggestions:
        result["action_suggestion"] = "; ".join(suggestions)
    # 砖型建议合并到 action_suggestion
    if b_suggestion and b_suggestion not in result.get("action_suggestion", ""):
        b_with_tag = "[砖型图] " + b_suggestion
        if result["action_suggestion"]:
            result["action_suggestion"] += "; " + b_with_tag
        else:
            result["action_suggestion"] = b_with_tag

    return result


# ── 主循环 ───────────────────────────────────────────────────

def run_position_helper_cycle(config: dict) -> dict:
    """执行一次完整的持仓助手分析循环。

    流程: 读持仓池 → 获取数据 → 计算知行线 → 执行检测 → 保存 → 通知
    """
    from pipeline.data_source import create_source, is_trading_day

    # BUG-00020 修复：非交易日跳过完整周期
    if not is_trading_day():
        logger.info("今日非交易日，跳过持仓助手分析")
        return {"status": "skipped_non_trading_day", "alert_count": 0}

    # 1. 读取持仓池
    db_path = Path(config.get("database", {}).get("path", ""))
    if not db_path.is_absolute():
        db_path = _PROJECT_ROOT / db_path

    with PositionHelperDB(db_path) as db:
        positions = db.list_pool_stocks()

    if not positions:
        logger.info("持仓池为空，跳过分析")
        return {"status": "empty", "alert_count": 0}

    logger.info("持仓池: %d 只标的", len(positions))

    # 1.5 解析每只持仓的买入日期（优先级: buy_date > 最早交易 > added_at）
    codes = [p["code"] for p in positions]
    with PositionHelperDB(db_path) as db:
        earliest_buy_dates = db.get_earliest_buy_dates(codes)
    for pos in positions:
        code = pos["code"]
        pos["buy_date"] = (
            pos.get("buy_date")
            or earliest_buy_dates.get(code)
            or pos.get("added_at", "")
        )

    # 2. 初始化数据源（使用全局配置）
    from pipeline.data_source import create_source_from_global_config
    source = create_source_from_global_config()

    # 3. 逐只处理
    results = []
    for pos in positions:
        code = pos["code"]
        name = pos["name"]
        logger.debug("处理 %s %s", code, name)
        result = _fetch_and_analyze(code, pos, source, config)
        if result is not None:
            results.append(result)

    if not results:
        logger.warning("所有标的均无有效数据")
        with PositionHelperDB(db_path) as db:
            db.create_ph_analysis_run(
                pool_size=len(positions),
                config=config,
                summary={"alert_count": 0},
                status="no_data",
                error_msg="所有标的均无有效数据",
            )
        return {"status": "no_data", "alert_count": 0}

    # 4. 统计告警
    triggered = [r for r in results if r["alert_level"] != "none"]
    alert_count = len(triggered)
    urgent_count = sum(1 for r in results if r["alert_level"] == "urgent")
    warning_count = sum(1 for r in results if r["alert_level"] == "warning")

    # 5. 保存到数据库
    summary = {
        "alert_count": alert_count,
        "urgent_count": urgent_count,
        "warning_count": warning_count,
        "total_count": len(results),
    }
    with PositionHelperDB(db_path) as db:
        run_id = db.create_ph_analysis_run(
            pool_size=len(positions),
            config=config,
            summary=summary,
        )
        db.save_ph_analysis_results(run_id, results)
        logger.info("运行记录: run_id=%d, 保存 %d 条结果", run_id, len(results))

    # 6. 发送通知（发送所有持仓，按告警级别分组）
    if results:
        _send_notifications(config, run_id, results, db_path)

    logger.info("分析完成！紧急=%d, 预警=%d, 共=%d/%d",
                urgent_count, warning_count, alert_count, len(results))

    return {
        "status": "success",
        "run_id": run_id,
        "pool_size": len(positions),
        "alert_count": alert_count,
        "urgent_count": urgent_count,
        "warning_count": warning_count,
        "triggered_count": alert_count,
    }


# ── 通知格式化 ───────────────────────────────────────────────

def _format_notification(all_results: list[dict]) -> tuple[str, str]:
    """格式化通知标题和内容（Markdown格式）。

    Args:
        all_results: 所有持仓的分析结果（包括无告警的持仓）
    """
    now = datetime.now().strftime("%Y-%m-%d %H:%M")

    title = f"持仓助手分析报告 ({now})"

    # 按告警级别分组
    urgent = [t for t in all_results if t["alert_level"] == "urgent"]
    warning = [t for t in all_results if t["alert_level"] == "warning"]
    info = [t for t in all_results if t["alert_level"] == "info"]
    none = [t for t in all_results if t["alert_level"] == "none"]
    triggered_count = len(urgent) + len(warning) + len(info)

    lines = [
        f"> 总池 **{len(all_results)}** 只 | 触发告警 **{triggered_count}** 只",
        "",
    ]

    def _table(stocks: list[dict], header: str) -> None:
        if not stocks:
            return
        lines.append(f"### {header}")
        lines.append("| 代码 | 名称 | 当前价 | 涨跌% | 砖型趋势 | 建议 |")
        lines.append("|------|------|--------|-------|----------|------|")
        for s in stocks:
            suggestion = s.get("action_suggestion", "—")
            # 砖型趋势图标
            brick_trend = s.get("brick_trend", "")
            if brick_trend:
                icon_map = {"红": "🔴", "绿": "🟢"}
                trend_icons = "".join(icon_map.get(c, c) for c in brick_trend)
            else:
                trend_icons = "—"
            # 限制建议长度，避免通知过长
            if len(suggestion) > 50:
                suggestion = suggestion[:47] + "..."
            lines.append(
                f"| {s['code']} | {s.get('name', '')} | "
                f"{s['current_price']:.2f} | {s['change_pct']:+.2f}% | "
                f"{trend_icons} | {suggestion} |"
            )
        lines.append("")

    _table(urgent, "🔴 紧急（DD止损 / 黄线跌破）")
    _table(warning, "🟡 预警（白线跌破）")
    _table(info, "🟢 提醒（涨幅减仓）")
    _table(none, "📋 其他持仓")

    return title, "\n".join(lines)


def _send_notifications(config: dict, run_id: int,
                        all_results: list[dict],
                        db_path: Path) -> None:
    """格式化并发送通知。"""
    notifier = NotifierFactory.create(config)
    if not notifier.enabled_channels:
        logger.info("无启用的通知渠道，跳过通知")
        return

    title, content = _format_notification(all_results)
    results = notifier.send_all(title, content)

    # 记录通知日志
    with PositionHelperDB(db_path) as db:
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


# ── CLI ─────────────────────────────────────────────────────

def main():
    import argparse
    parser = argparse.ArgumentParser(description="持仓助手")
    subparsers = parser.add_subparsers(dest="command")

    # pool
    pool_parser = subparsers.add_parser("pool", help="持仓池管理")
    pool_sub = pool_parser.add_subparsers(dest="pool_action")

    pool_add = pool_sub.add_parser("add", help="添加持仓")
    pool_add.add_argument("code", help="股票代码")
    pool_add.add_argument("--name", default="", help="股票名称")
    pool_add.add_argument("--shares", type=int, default=0, help="持仓数量")
    pool_add.add_argument("--avg-cost", type=float, default=0.0, help="平均成本价")
    pool_add.add_argument("--hold-type", choices=["heavy", "wave"], default="heavy",
                        help="持仓方式: heavy=重仓短线, wave=分仓波段")
    pool_add.add_argument("--notes", default="", help="备注")
    pool_add.set_defaults(func=lambda a: _cmd_pool_add(a))

    pool_remove = pool_sub.add_parser("remove", help="移除持仓")
    pool_remove.add_argument("code", help="股票代码")
    pool_remove.set_defaults(func=lambda a: _cmd_pool_remove(a))

    pool_list = pool_sub.add_parser("list", help="列出持仓")
    pool_list.add_argument("--hold-type", choices=["heavy", "wave"],
                          help="按持仓方式筛选")
    pool_list.set_defaults(func=lambda a: _cmd_pool_list(a))

    # trans
    trans_parser = subparsers.add_parser("trans", help="交易记录管理")
    trans_sub = trans_parser.add_subparsers(dest="trans_action")

    trans_add = trans_sub.add_parser("add", help="添加交易记录")
    trans_add.add_argument("code", help="股票代码")
    trans_add.add_argument("--type", choices=["buy", "sell"], required=True,
                         help="交易类型")
    trans_add.add_argument("--price", type=float, required=True, help="成交价格")
    trans_add.add_argument("--shares", type=int, required=True, help="成交数量")
    trans_add.add_argument("--date", required=True, help="成交日期 (YYYY-MM-DD)")
    trans_add.add_argument("--notes", default="", help="备注")
    trans_add.set_defaults(func=lambda a: _cmd_trans_add(a))

    trans_list = trans_sub.add_parser("list", help="列出交易记录")
    trans_list.add_argument("--code", help="按股票代码筛选")
    trans_list.add_argument("--limit", type=int, default=50, help="显示条数")
    trans_list.set_defaults(func=lambda a: _cmd_trans_list(a))

    # run
    run_parser = subparsers.add_parser("run", help="执行一次分析")
    run_parser.add_argument("--config", type=Path, help="配置文件路径")
    run_parser.set_defaults(func=lambda a: _cmd_run(a))

    # schedule
    schedule_parser = subparsers.add_parser("schedule", help="启动定时调度")
    schedule_parser.add_argument("--config", type=Path, help="配置文件路径")
    schedule_parser.set_defaults(func=lambda a: _cmd_schedule(a))

    args = parser.parse_args()
    if not args.command:
        parser.print_help()
        return
    if hasattr(args, "func"):
        args.func(args)
    else:
        parser.parse_args([args.command, "--help"])


def _load_config(config_path: Path | None = None) -> dict:
    """加载配置。"""
    path = config_path or _DEFAULT_CONFIG_PATH
    if not path.exists():
        print(f"[错误] 配置文件不存在: {path}")
        sys.exit(1)
    with open(path, "r", encoding="utf-8") as f:
        return yaml.safe_load(f)


# ── pool 命令 ───────────────────────────────────────────────

def _cmd_pool_add(args) -> None:
    with PositionHelperDB() as db:
        db.add_pool_stock(
            args.code, args.name, args.shares, args.avg_cost,
            args.hold_type, args.notes
        )
        print(f"已添加持仓: {args.code} {args.name or ''} "
              f"{args.shares}股 @{args.avg_cost:.2f} ({args.hold_type})")


def _cmd_pool_remove(args) -> None:
    with PositionHelperDB() as db:
        if db.remove_pool_stock(args.code):
            print(f"已移除持仓: {args.code}")
        else:
            print(f"未找到持仓: {args.code}")


def _cmd_pool_list(args) -> None:
    with PositionHelperDB() as db:
        positions = db.list_pool_stocks(hold_type=getattr(args, "hold_type", None))
    if not positions:
        print("持仓池为空")
        return
    print(f"共 {len(positions)} 只持仓：")
    print("-" * 70)
    for p in positions:
        type_name = "重仓短线" if p["hold_type"] == "heavy" else "分仓波段"
        print(f"  {p['code']}  {p['name'] or '':<8}  {p['shares']:>4}股  "
              f"@{p['avg_cost']:>7.2f}  [{type_name}]")


# ── trans 命令 ───────────────────────────────────────────────

def _cmd_trans_add(args) -> None:
    with PositionHelperDB() as db:
        # 获取股票名称
        pos = db.get_position(args.code)
        name = pos["name"] if pos else ""

        result = db.add_transaction(
            args.code, name, args.type, args.price,
            args.shares, args.date, args.notes
        )
        type_name = "买入" if args.type == "buy" else "卖出"
        if result.get("closed"):
            print(f"已添加{type_name}记录并触发清仓: {args.code}")
            print(f"  当前持仓: {result['shares']}股")
        else:
            print(f"已添加{type_name}记录: {args.code}")
            print(f"  成交: {args.price:.2f} × {args.shares}股 = {args.price * args.shares:.2f}")
            print(f"  当前持仓: {result['shares']}股 @ {result['avg_cost']:.2f}")


def _cmd_trans_list(args) -> None:
    with PositionHelperDB() as db:
        trans = db.list_transactions(code=getattr(args, "code", None),
                                     limit=args.limit)
    if not trans:
        print("无交易记录")
        return
    print(f"共 {len(trans)} 条交易记录：")
    print("-" * 70)
    for t in trans:
        type_name = "买入" if t["trans_type"] == "buy" else "卖出"
        print(f"  {t['trans_date']}  {t['code']}  {t['name'] or '':<8}  "
              f"{type_name}  {t['price']:.2f} × {t['shares']}股 "
              f"= {t['amount']:.2f}")


# ── run 命令 ────────────────────────────────────────────────

def _cmd_run(args) -> None:
    config = _load_config(getattr(args, "config", None))
    result = run_position_helper_cycle(config)
    if result.get("status") == "failed":
        sys.exit(1)
    if result.get("status") == "skipped_non_trading_day":
        print("今日非交易日，跳过分析")
        return

    print(f"\n分析完成: run_id={result.get('run_id', 'N/A')}")
    print(f"  持仓池: {result.get('pool_size', 0)} 只")
    print(f"  紧急: {result.get('urgent_count', 0)} 只")
    print(f"  预警: {result.get('warning_count', 0)} 只")
    print(f"  总告警: {result.get('alert_count', 0)} 只")


# ── schedule 命令 ────────────────────────────────────────────

def _cmd_schedule(args) -> None:
    from pipeline.scheduler import MonitorScheduler

    config = _load_config(getattr(args, "config", None))

    schedule_cfg = config.get("schedule", {})
    if not schedule_cfg.get("enabled", False):
        print("定时调度未启用，请在配置文件中设置 schedule.enabled=true")
        sys.exit(1)

    scheduler = MonitorScheduler(config, run_position_helper_cycle)
    print(f"持仓助手定时调度已启动")
    print(f"  调度时间: {schedule_cfg.get('hour', 15):02d}:{schedule_cfg.get('minute', 30):02d}")
    print(f"  工作日: {schedule_cfg.get('day_of_week', 'mon-fri')}")

    interval_cfg = schedule_cfg.get("interval", {})
    if interval_cfg.get("enabled", False):
        print(f"  间隔执行: 每{interval_cfg.get('minutes', 5)}分钟")
        for s, e in interval_cfg.get("time_ranges", []):
            print(f"    时间段: {s} - {e}")

    print("按 Ctrl+C 停止")
    print()

    try:
        scheduler.start_blocking()
    except KeyboardInterrupt:
        print("\n调度已停止")
        scheduler.stop()


if __name__ == "__main__":
    main()
