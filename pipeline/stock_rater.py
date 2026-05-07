# -*- coding: utf-8 -*-
"""
Z哥战法股票批量评分引擎

支持CLI调用和模块导入：
  python -m pipeline.stock_rater                    # 使用默认配置
  python -m pipeline.stock_rater /path/to/csv_dir   # 指定数据目录
  python -m pipeline.stock_rater /path/to/000423.csv # 单文件评分
"""
from __future__ import annotations

import csv
import json
import logging
import sys
from dataclasses import dataclass, field, asdict
from datetime import datetime
from pathlib import Path
from typing import List, Optional, Tuple

import yaml

if __name__ == "__main__" and __package__ is None:
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

_PROJECT_ROOT = Path(__file__).resolve().parent.parent
_CONFIG_PATH = _PROJECT_ROOT / "config" / "stock_rater.yaml"

logger = logging.getLogger("stock_rater")

# ── 数据结构 ──────────────────────────────────────────────


@dataclass
class KLineRow:
    date: str
    open: float
    close: float
    high: float
    low: float
    volume: float


@dataclass
class RatingResult:
    rank: int = 0
    code: str = ""
    industry: str = ""
    sub_industry: str = ""
    close: float = 0.0
    change_pct: float = 0.0
    vol_ratio: float = 1.0
    position_pct: float = 50.0
    trend: int = 50
    weekly_trend: int = 50  # 周线趋势分类分（多头控盘=90/震荡=55/逆势=25）
    position: int = 50
    volume: int = 50
    abnormal: int = 50
    n_type: int = 50          # 上涨N型回调到位分
    chart_perfect: int = 50   # 图形完美度分
    rr_score: int = 50
    kdj: int = 50          # KDJ评分维度分
    bonus: int = 0
    total: float = 0.0
    grade: str = "C"
    verdict: str = "FAIL"
    signal_type: str = "其他"
    signal_name: str = "趋势疲弱"
    trend_class: str = "震荡"  # 多头控盘 / 震荡 / 逆势
    stop: float = 0.0
    stop_tight: float = 0.0  # B1紧止损（当日低-0.05）
    target: float = 0.0
    rr_ratio: float = 1.0
    rr_tight: float = 0.0   # B1紧止损盈亏比
    rr_normal: float = 0.0  # B1常规止损盈亏比
    comment: str = ""


# ── 配置加载 ──────────────────────────────────────────────

DEFAULT_WEIGHTS = {
    "trend": 0.05,
    "weekly_trend": 0.05,
    "position": 0.05,
    "volume": 0.05,
    "abnormal": 0.05,
    "n_type_pullback": 0.45,
    "chart_perfection": 0.15,
    "risk_reward": 0.10,
    "kdj": 0.05,
}


def load_config(config_path: Path = _CONFIG_PATH) -> dict:
    if not config_path.exists():
        return {"weights": DEFAULT_WEIGHTS}
    with open(config_path, "r", encoding="utf-8") as f:
        cfg = yaml.safe_load(f) or {}
    if "weights" not in cfg:
        cfg["weights"] = DEFAULT_WEIGHTS
    return cfg


# ── CSV读取 ──────────────────────────────────────────────


def read_csv(filepath: Path) -> List[KLineRow]:
    rows = []
    with open(filepath, "r", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        for row in reader:
            rows.append(KLineRow(
                date=row["date"],
                open=float(row["open"]),
                close=float(row["close"]),
                high=float(row["high"]),
                low=float(row["low"]),
                volume=float(row["volume"]),
            ))
    return rows


# ── 技术指标 ──────────────────────────────────────────────


def calc_ma(values: List[float], period: int) -> List[Optional[float]]:
    result: List[Optional[float]] = []
    for i in range(len(values)):
        if i < period - 1:
            result.append(None)
        else:
            result.append(sum(values[i - period + 1: i + 1]) / period)
    return result


def calc_ma_slope(ma_values: List[Optional[float]], idx: int, period: int = 3) -> float:
    if idx < period or ma_values[idx] is None or ma_values[idx - period] is None:
        return 0.0
    prev = ma_values[idx - period]
    if prev == 0:
        return 0.0
    return (ma_values[idx] - prev) / prev * 100


def calc_volume_ratio(volumes: List[float], idx: int, period: int = 5) -> float:
    if idx < period:
        return 1.0
    avg_vol = sum(volumes[idx - period: idx]) / period
    return volumes[idx] / avg_vol if avg_vol > 0 else 1.0


def calc_position(close: float, range_high: float, range_low: float) -> float:
    if range_high == range_low:
        return 50.0
    return (close - range_low) / (range_high - range_low) * 100


def calc_kdj(highs: List[float], lows: List[float], closes: List[float],
             period: int = 9) -> Tuple[List[float], List[float], List[float]]:
    k_vals, d_vals, j_vals = [], [], []
    prev_k, prev_d = 50.0, 50.0
    for i in range(len(closes)):
        if i < period - 1:
            k_vals.append(50.0)
            d_vals.append(50.0)
            j_vals.append(50.0)
            continue
        high_n = max(highs[i - period + 1: i + 1])
        low_n = min(lows[i - period + 1: i + 1])
        rsv = (closes[i] - low_n) / (high_n - low_n) * 100 if high_n != low_n else 50.0
        k = 2 / 3 * prev_k + 1 / 3 * rsv
        d = 2 / 3 * prev_d + 1 / 3 * k
        j = 3 * k - 2 * d
        prev_k, prev_d = k, d
        k_vals.append(k)
        d_vals.append(d)
        j_vals.append(j)
    return k_vals, d_vals, j_vals


# ── KDJ评分 ─────────────────────────────────────────────

# J值绝对水平评分表（从低到高，低于threshold得分score）
_J_ABS_SCORES = [
    (-15, 100),  # 极度超卖（黄金坑）
    (-5,  85),   # 深度超卖
    (0,   70),   # 超卖
    (20,  55),   # 偏弱
    (50,  40),   # 中性
    (80,  25),   # 偏强
]

# J值历史分位数评分表
_J_QUANTILE_SCORES = [
    (0.05, 100),  # <= 5%: 历史极端低位
    (0.10, 90),   # 5%~10%: 历史极低
    (0.20, 75),   # 10%~20%: 历史偏低
    (0.40, 55),   # 20%~40%: 偏低
    (0.60, 40),   # 40%~60%: 中位
]


def score_kdj(j_vals: List[float], idx: int) -> float:
    """KDJ评分维度：J值水平(绝对+历史分位取高)×0.65 + 拐头趋势×0.35"""

    j_today = j_vals[idx]

    # F-01: J值绝对水平
    abs_score = 10  # 默认：超买
    for threshold, score in _J_ABS_SCORES:
        if j_today < threshold:
            abs_score = score
            break

    # F-02: J值历史分位数（expanding窗口，无未来信息泄露）
    hist = j_vals[:idx + 1]
    if len(hist) >= 20:
        q = sum(1 for v in hist if v <= j_today) / len(hist)
        q_score = 20  # 默认：偏高
        for threshold, score in _J_QUANTILE_SCORES:
            if q <= threshold:
                q_score = score
                break
    else:
        q_score = 40  # 数据不足，给中性分

    # 取两者较高值
    j_level_score = max(abs_score, q_score)

    # F-03: J值拐头趋势
    if idx >= 2:
        j2, j1, j0 = j_vals[idx - 2], j_vals[idx - 1], j_vals[idx]
        if j2 > j1 and j1 < j0:       # V型反转
            trend_score = 100
        elif j2 < j1 < j0:             # 持续上行
            trend_score = 80
        elif j1 < j0:                   # 当日拐头
            trend_score = 60
        elif abs(j0 - j1) < 1:         # 横盘
            trend_score = 40
        else:                           # 仍在下行
            trend_score = 15
    elif idx >= 1 and j_vals[idx - 1] < j_vals[idx]:
        trend_score = 60
    else:
        trend_score = 40  # 数据不足

    return j_level_score * 0.65 + trend_score * 0.35


def daily_to_weekly(rows: List[KLineRow]) -> List[KLineRow]:
    """将日线数据按自然周聚合为周K线。

    每周一~五归为一根周K：
    - open 取周首日开盘
    - close 取周末日收盘
    - high 取周内最高
    - low 取周内最低
    - volume 取周内成交量之和
    """
    if not rows:
        return []

    from datetime import datetime as _dt

    weeks: dict = {}  # key: (year, week), value: KLineRow fields
    for r in rows:
        try:
            d = _dt.strptime(r.date, "%Y-%m-%d")
        except ValueError:
            try:
                d = _dt.strptime(r.date, "%Y%m%d")
            except ValueError:
                continue
        iso = d.isocalendar()
        key = (iso[0], iso[1])  # (year, week)

        if key not in weeks:
            weeks[key] = {
                "date": r.date,
                "open": r.open,
                "close": r.close,
                "high": r.high,
                "low": r.low,
                "volume": r.volume,
            }
        else:
            w = weeks[key]
            w["close"] = r.close
            w["high"] = max(w["high"], r.high)
            w["low"] = min(w["low"], r.low)
            w["volume"] += r.volume

    # 按日期排序
    sorted_keys = sorted(weeks.keys(), key=lambda k: k[0] * 100 + k[1])
    return [KLineRow(
        date=weeks[k]["date"],
        open=weeks[k]["open"],
        close=weeks[k]["close"],
        high=weeks[k]["high"],
        low=weeks[k]["low"],
        volume=weeks[k]["volume"],
    ) for k in sorted_keys]


# ── N型结构检测工具 ──────────────────────────────────────────


def detect_swing_points(highs: List[float], lows: List[float],
                        left: int = 3, right: int = 3) -> Tuple[List[dict], List[dict]]:
    """检测局部最高点(阻力位)和局部最低点(支撑位)。

    滑动窗口法: high[i]在左右N根K线内为最大值 → 阻力位;
                 low[i]在左右N根K线内为最小值 → 支撑位。

    Returns:
        (peaks, valleys) 各为 [{"idx": int, "price": float}, ...]
    """
    peaks: List[dict] = []
    valleys: List[dict] = []
    n = len(highs)
    for i in range(left, n - right):
        # 阻力位检测
        window_highs = highs[i - left: i + right + 1]
        if highs[i] == max(window_highs):
            if not peaks or i - peaks[-1]["idx"] > right:
                peaks.append({"idx": i, "price": highs[i]})
        # 支撑位检测
        window_lows = lows[i - left: i + right + 1]
        if lows[i] == min(window_lows):
            if not valleys or i - valleys[-1]["idx"] > right:
                valleys.append({"idx": i, "price": lows[i]})
    return peaks, valleys


def detect_ground_volume(volumes: List[float], idx: int, period: int = 30) -> Tuple[bool, float]:
    """检测地量(成交量达到近N日低位水平)。

    Returns:
        (is_ground, ratio) ratio = 当前量 / 期间均量
    """
    if idx < period:
        return False, 1.0
    recent_vols = volumes[idx - period + 1: idx + 1]
    min_vol = min(recent_vols)
    avg_vol = sum(recent_vols) / len(recent_vols)
    ratio = volumes[idx] / avg_vol if avg_vol > 0 else 1.0
    # 放宽阈值: 当前量 <= 最小量1.2倍 且 < 均量80%
    is_ground = volumes[idx] <= min_vol * 1.2 and ratio < 0.8
    return is_ground, round(ratio, 2)


def detect_bottom_reversal_candle(opens: List[float], closes: List[float],
                                  highs: List[float], lows: List[float],
                                  idx: int) -> Tuple[bool, str]:
    """检测最近1-3天的底部反转K线形态。

    检测: 十字星 / 长下影线 / 实体缩小序列
    Returns:
        (detected, pattern_name)
    """
    if idx < 2:
        return False, ""

    # 十字星: 实体 < 真实波幅的10%
    body = abs(closes[idx] - opens[idx])
    total_range = highs[idx] - lows[idx]
    if total_range > 0 and body / total_range < 0.1:
        return True, "十字星"

    # 长下影线: 下影线 >= 实体的2倍
    lower_shadow = min(opens[idx], closes[idx]) - lows[idx]
    if body > 0 and lower_shadow >= body * 2:
        return True, "长下影线"

    # 实体缩小序列: 过去3天实体递减且最后一天 < 第一天50%
    if idx >= 2:
        bodies = [abs(closes[i] - opens[i]) for i in range(idx - 2, idx + 1)]
        if bodies[0] > bodies[1] > bodies[2] and bodies[2] < bodies[0] * 0.5:
            return True, "实体缩小"

    return False, ""


def is_descending_n_type(highs: List[float], lows: List[float],
                         closes: List[float], ma20: list,
                         idx: int, lookback: int = 60) -> bool:
    """检测下跌N型结构(高点不断降低 + 低点不断降低)。

    下跌N型 = 空头趋势中的反弹陷阱，应强制FAIL。
    Returns:
        True 表示是下跌N型
    """
    if idx < 30:
        return False

    start = max(0, idx - lookback)
    # MA20必须下行才有可能是下跌N型
    slope20 = calc_ma_slope(ma20, idx, 5)
    if slope20 > 0:
        return False

    peaks, valleys = detect_swing_points(
        highs[start: idx + 1], lows[start: idx + 1]
    )

    if len(peaks) < 2 or len(valleys) < 2:
        return False

    # 最近3个阻力位不断降低
    recent_peaks = peaks[-3:] if len(peaks) >= 3 else peaks[-2:]
    descending_peaks = all(
        recent_peaks[i]["price"] > recent_peaks[i + 1]["price"]
        for i in range(len(recent_peaks) - 1)
    )

    # 最近3个支撑位不断降低
    recent_valleys = valleys[-3:] if len(valleys) >= 3 else valleys[-2:]
    descending_valleys = all(
        recent_valleys[i]["price"] > recent_valleys[i + 1]["price"]
        for i in range(len(recent_valleys) - 1)
    )

    return descending_peaks and descending_valleys


def score_n_type_pullback(closes: List[float], highs: List[float],
                          lows: List[float], volumes: List[float],
                          ma20: list, idx: int,
                          lookback: int = 60) -> Tuple[int, dict]:
    """上涨N型回调到位评分 — B1战法的核心维度。

    4个子评分:
    - 上涨趋势背景 (0-30): MA20方向、阻力位/支撑位抬高
    - 回调深度 (0-25): 从最近阻力位回调10-25%最优
    - 成交量收缩 (0-25): 回调期量能 vs 阻力位量能
    - 支撑位质量 (0-20): 当前价接近MA20或前支撑位

    Returns:
        (score, details)
    """
    if idx < 30:
        return 50, {"reason": "数据不足"}

    details: dict = {}
    start = max(0, idx - lookback)

    # === 子评分1: 上涨趋势背景 (0-30) ===
    trend_bg = 0
    slope20_3d = calc_ma_slope(ma20, idx, 3)

    if slope20_3d > 1.0:
        trend_bg += 15
    elif slope20_3d > 0:
        trend_bg += 12
    elif slope20_3d > -1.0:
        trend_bg += 8
    elif slope20_3d > -2.0:
        trend_bg += 4

    peaks, valleys = detect_swing_points(
        highs[start: idx + 1], lows[start: idx + 1]
    )

    # 阻力位抬高
    if len(peaks) >= 2:
        if peaks[-1]["price"] > peaks[-2]["price"]:
            trend_bg += 10
            if len(peaks) >= 3 and peaks[-2]["price"] > peaks[-3]["price"]:
                trend_bg += 5
    elif len(peaks) == 1:
        trend_bg += 3

    # 支撑位抬高
    if len(valleys) >= 2 and valleys[-1]["price"] > valleys[-2]["price"]:
        trend_bg += 5

    # 整体涨幅
    range_start_close = closes[start]
    overall_rise = (closes[idx] - range_start_close) / range_start_close * 100
    if overall_rise > 30:
        trend_bg += 5

    details["trend_bg"] = min(30, trend_bg)

    # === 子评分2: 回调深度 (0-25) ===
    pullback_score = 0
    if peaks:
        last_peak_price = peaks[-1]["price"]
        pullback_depth = (last_peak_price - closes[idx]) / last_peak_price * 100

        if 10 <= pullback_depth <= 30:
            pullback_score = 25  # 完美回调区间(扩大至30%)
        elif 5 <= pullback_depth <= 35:
            pullback_score = 20  # 可接受区间
        elif pullback_depth < 5:
            pullback_score = 5   # 尚未充分回调
        else:
            pullback_score = 3   # 回调过深

        details["pullback_depth"] = round(pullback_depth, 1)
    else:
        pullback_score = 5
        details["pullback_depth"] = None

    details["pullback"] = pullback_score

    # === 子评分3: 成交量收缩 (0-25) ===
    vol_score = 0
    if peaks:
        last_peak_idx = peaks[-1]["idx"] + start
        peak_region_start = max(0, last_peak_idx - 3)
        peak_region_end = min(len(volumes), last_peak_idx + 4)
        peak_vol_max = max(volumes[peak_region_start: peak_region_end])

        # 近5日均量 vs 放量区域最大量
        recent_avg_vol = sum(volumes[max(0, idx - 4): idx + 1]) / min(5, idx + 1)
        vol_ratio_pb = recent_avg_vol / peak_vol_max if peak_vol_max > 0 else 1.0

        # 同时计算 vs 20日均量的收缩度
        avg_vol_20 = sum(volumes[max(0, idx - 20): idx]) / min(20, idx) if idx > 0 else 1
        vol_ratio_20 = recent_avg_vol / avg_vol_20 if avg_vol_20 > 0 else 1.0

        # 取两个比率中更好的一个
        best_ratio = min(vol_ratio_pb, vol_ratio_20)

        if best_ratio < 0.3:
            vol_score = 25
        elif best_ratio < 0.5:
            vol_score = 22
        elif best_ratio < 0.7:
            vol_score = 18
        elif best_ratio < 1.0:
            vol_score = 12
        else:
            vol_score = 5

        details["vol_shrink_ratio"] = round(best_ratio, 2)

    # 连续缩量加成
    if idx >= 5:
        avg_vol_20 = sum(volumes[max(0, idx - 20): idx]) / min(20, idx) if idx > 0 else 1
        shrink_days = sum(
            1 for i in range(max(0, idx - 4), idx + 1)
            if volumes[i] < avg_vol_20 * 0.7
        )
        if shrink_days >= 4:
            vol_score = min(25, vol_score + 5)

    details["volume"] = vol_score

    # === 子评分4: 支撑位质量 (0-20) ===
    support_score = 0
    ma20_v = ma20[idx]
    if ma20_v is not None:
        price_to_ma20 = (closes[idx] - ma20_v) / ma20_v * 100
        if -3 <= price_to_ma20 <= 3:
            support_score += 10  # 精确回调至MA20
        elif -5 <= price_to_ma20 <= 8:
            support_score += 7   # 接近MA20
        elif -10 <= price_to_ma20 <= 15:
            support_score += 4   # 较远但可接受(深回调)
        elif price_to_ma20 < -10:
            support_score += 2   # 远低于MA20
        else:
            support_score += 4   # 高于MA20

    if valleys:
        last_valley_price = valleys[-1]["price"]
        price_to_valley = (closes[idx] - last_valley_price) / last_valley_price * 100
        if -3 <= price_to_valley <= 5:
            support_score += 10
        elif -5 <= price_to_valley <= 10:
            support_score += 7
        elif 10 < price_to_valley <= 25:
            # 远离前低但仍在上涨趋势中
            support_score += 3

    details["support"] = min(20, support_score)

    total = details["trend_bg"] + details["pullback"] + details["volume"] + details["support"]

    # 强势N型加成: 趋势背景好 + 回调到位
    if details["trend_bg"] >= 25 and details["pullback"] >= 20 and details["volume"] >= 10:
        total = min(100, total + 8)

    return min(100, max(0, total)), details


def score_chart_perfection(closes: List[float], highs: List[float],
                           lows: List[float], volumes: List[float],
                           idx: int, lookback: int = 30) -> int:
    """图形完美度评分 — N型结构的规整程度。

    3个维度:
    - 回调平滑度 (0-40): 日内波幅逐渐减小
    - 一致缩量 (0-30): 后半段量能 < 前半段
    - 清晰支撑位 (0-30): 收盘价接近近期低点
    """
    if idx < 20:
        return 50

    start = max(0, idx - lookback)
    score = 0

    # 1. 回调平滑度
    daily_ranges = [(highs[i] - lows[i]) / closes[i] * 100 for i in range(start, idx + 1)]
    mid = len(daily_ranges) // 2
    if mid > 0:
        first_avg = sum(daily_ranges[:mid]) / mid
        second_avg = sum(daily_ranges[mid:]) / (len(daily_ranges) - mid)
        if second_avg < first_avg * 0.8:
            score += 40
        elif second_avg < first_avg:
            score += 25
        else:
            score += 5

    # 2. 一致缩量
    if mid > 0:
        avg_first = sum(volumes[start: start + mid]) / mid
        avg_second = sum(volumes[start + mid: idx + 1]) / (idx + 1 - start - mid)
        vol_shrink = avg_second / avg_first if avg_first > 0 else 1
        if vol_shrink < 0.5:
            score += 30
        elif vol_shrink < 0.7:
            score += 20
        elif vol_shrink < 1.0:
            score += 10

    # 3. 清晰支撑位
    recent_lows = lows[max(0, idx - 5): idx + 1]
    if recent_lows:
        min_recent = min(recent_lows)
        price_near_low = abs(closes[idx] - min_recent) / closes[idx] * 100
        if price_near_low < 2:
            score += 30
        elif price_near_low < 5:
            score += 15

    return min(100, max(0, score))


# ── 四维度评分 ──────────────────────────────────────────


def score_trend(closes: List[float], ma5: list, ma10: list, ma20: list, idx: int) -> int:
    if idx < 20:
        return 50

    ma5_v = ma5[idx]
    ma10_v = ma10[idx]
    ma20_v = ma20[idx]
    if ma5_v is None or ma10_v is None or ma20_v is None:
        return 50

    slope5 = calc_ma_slope(ma5, idx, 3)
    slope10 = calc_ma_slope(ma10, idx, 3)
    slope20 = calc_ma_slope(ma20, idx, 3)

    # 上涨趋势上下文判断 — MA20是最终趋势判据
    is_uptrend = slope20 > -1.0

    # 均线排列基础分
    if ma5_v > ma10_v > ma20_v:
        score = 85
    elif ma5_v > ma10_v and ma10_v > ma20_v * 0.99:
        score = 75
    elif ma5_v > ma10_v:
        score = 65
    elif ma5_v < ma10_v and ma10_v < ma20_v:
        # 空头排列: 区分趋势上下文
        if is_uptrend:
            score = 48  # 上涨趋势回调，不要太严厉
        else:
            score = 30
    elif ma5_v < ma10_v:
        # MA5<MA10但MA10未跌破MA20
        if is_uptrend:
            score = 55  # 上涨趋势中的健康回调(B1区域!)
        else:
            score = 30
    else:
        score = 50

    # MA5斜率调整 — 上涨趋势中减轻惩罚
    if slope5 > 0:
        score += min(15, int(slope5 / 0.5) * 5)
    else:
        if is_uptrend:
            score -= min(5, int(abs(slope5) / 1.0) * 3)
        else:
            score -= min(15, int(abs(slope5) / 0.5) * 5)

    # MA10斜率辅助
    if slope10 > 1:
        score += 3
    elif slope10 < -1:
        score -= 1 if is_uptrend else 3

    # 价格与MA5关系
    if idx >= 3:
        above = sum(1 for i in range(idx - 2, idx + 1) if closes[i] > ma5[i])
        if above >= 3:
            score += 5
        elif above == 0 and not is_uptrend:
            score -= 5  # 上涨趋势中价格低于MA5不扣分

    return max(0, min(100, score))


def classify_trend(closes: List[float], ma5: list, ma10: list, ma20: list, idx: int) -> str:
    """基于周线均线排列判断波段方式（七步法第一步：周线筛选N型结构）。

    Returns:
        '多头控盘' — 周线 MA5>MA10>MA20 且 MA20 向上（首选）
        '逆势'   — 周线 MA5<MA10<MA20 或 MA20 明显下行
        '震荡'   — 其他情况
    """
    if idx < 20:
        return "震荡"

    ma5_v = ma5[idx]
    ma10_v = ma10[idx]
    ma20_v = ma20[idx]
    if ma5_v is None or ma10_v is None or ma20_v is None:
        return "震荡"

    slope20 = calc_ma_slope(ma20, idx, 3)

    # 周线多头排列 + MA20 向上发散
    if ma5_v > ma10_v > ma20_v and slope20 > 0:
        return "多头控盘"

    # 周线空头排列 或 MA20 明显下行
    if (ma5_v < ma10_v < ma20_v) or slope20 < -0.5:
        return "逆势"

    return "震荡"


TREND_CLASS_SCORES = {"多头控盘": 90, "震荡": 55, "逆势": 25}


def classify_trend_score(trend_class: str) -> int:
    """将周线趋势分类映射为数值分数。"""
    return TREND_CLASS_SCORES.get(trend_class, 50)


def weekly_trend_multiplier(trend_class: str) -> float:
    """周线趋势分类 → bonus系数。多头控盘=1.0, 震荡=0.5, 逆势=0.3"""
    if trend_class == "多头控盘":
        return 1.0
    if trend_class == "震荡":
        return 0.5
    return 0.3


def calc_trend_multiplier(trend_score: int) -> float:
    """基于日线趋势分计算 bonus 趋势系数（线性衰减）。

    trend >= 70 → 1.0（全额 bonus）
    trend = 50  → 0.5（半额 bonus）
    trend <= 30 → 0.0（bonus 归零）
    """
    if trend_score >= 70:
        return 1.0
    if trend_score <= 30:
        return 0.0
    return (trend_score - 30) / 40.0


def score_position(close: float, position_pct: float, recent_high: float) -> int:
    if position_pct < 25:
        score = 92
    elif position_pct < 40:
        score = 82
    elif position_pct < 55:
        score = 72
    elif position_pct < 70:
        score = 62
    elif position_pct < 80:
        score = 52
    elif position_pct < 90:
        score = 42
    else:
        score = 30

    if recent_high > 0:
        upside = (recent_high - close) / close * 100
        score += 3 if upside > 30 else (-5 if upside < 5 else 0)

    return max(0, min(100, score))


def score_volume(volumes: List[float], closes: List[float], idx: int,
                 ma20: Optional[list] = None) -> int:
    if idx < 10:
        return 50

    # 上涨趋势上下文判断
    is_uptrend = False
    if ma20 is not None and idx < len(ma20) and ma20[idx] is not None:
        slope20 = calc_ma_slope(ma20, idx, 5)
        is_uptrend = slope20 > -0.5

    # 涨跌量比
    up_vols, down_vols = [], []
    for i in range(max(0, idx - 10), idx + 1):
        (up_vols if (i == 0 or closes[i] > closes[i - 1]) else down_vols).append(volumes[i])

    avg_up = sum(up_vols) / len(up_vols) if up_vols else 0
    avg_down = sum(down_vols) / len(down_vols) if down_vols else 1
    ratio = avg_up / avg_down if avg_down > 0 else 2.0

    # 上涨趋势中: 缩量回调是利好(主力洗盘)，应得较高分
    if is_uptrend:
        if ratio >= 2.0:
            score = 92
        elif ratio >= 1.5:
            score = 85
        elif ratio >= 1.2:
            score = 78
        elif ratio >= 0.9:
            score = 72
        elif ratio >= 0.7:
            score = 68   # 缩量回调 = 上涨趋势中利好!
        elif ratio >= 0.5:
            score = 62   # 显著缩量 = 非常看涨
        else:
            score = 55   # 极端缩量
    else:
        # 非上涨趋势: 使用原始逻辑
        if ratio >= 2.0:
            score = 92
        elif ratio >= 1.5:
            score = 83
        elif ratio >= 1.2:
            score = 73
        elif ratio >= 0.9:
            score = 62
        elif ratio >= 0.7:
            score = 52
        elif ratio >= 0.5:
            score = 42
        else:
            score = 32

    # 最大量K线是否为阳线
    recent_vols = volumes[max(0, idx - 10): idx + 1]
    if recent_vols:
        max_local = recent_vols.index(max(recent_vols))
        actual = max(0, idx - 10) + max_local
        if actual > 0:
            score += 5 if closes[actual] >= closes[actual - 1] else -10

    # 放量大阴线检测
    avg_vol_10 = sum(volumes[max(0, idx - 10): idx]) / max(1, idx - max(0, idx - 10))
    for i in range(max(1, idx - 4), idx + 1):
        if volumes[i] > avg_vol_10 * 2 and closes[i] < closes[i - 1]:
            score -= 10
            break

    # 最后一天缩量 — 上涨趋势中加更多分
    if idx >= 5:
        avg5 = sum(volumes[idx - 5: idx]) / 5
        if volumes[idx] < avg5 * 0.8:
            score += 5 if is_uptrend else 3

    return max(0, min(100, score))


def score_abnormal(closes: List[float], volumes: List[float],
                   highs: List[float], lows: List[float], idx: int) -> int:
    if idx < 10:
        return 50

    lookback = min(60, idx)
    range_low = min(lows[idx - lookback: idx + 1])
    total_rise = (closes[idx] - range_low) / range_low * 100 if range_low > 0 else 0

    avg_vol_20 = sum(volumes[max(0, idx - 20): idx]) / min(20, idx) if idx > 0 else 1
    abnormal_days = 0
    max_vol_ratio = 0.0

    for i in range(max(0, idx - lookback), idx + 1):
        vr = volumes[i] / avg_vol_20 if avg_vol_20 > 0 else 1
        max_vol_ratio = max(max_vol_ratio, vr)
        if vr > 2.0 and (i == 0 or closes[i] > closes[i - 1]):
            abnormal_days += 1

    # 基于涨幅
    if total_rise > 100:
        score = 25
    elif total_rise > 80:
        score = 38
    elif total_rise > 60:
        score = 50
    elif total_rise > 50:
        score = 58
    elif total_rise > 40:
        score = 65
    elif total_rise > 30:
        score = 72
    elif total_rise > 25:
        score = 78
    else:
        score = 85

    # 异常放量天数
    if abnormal_days >= 3:
        score += 12
    elif abnormal_days >= 2:
        score += 8
    elif abnormal_days >= 1:
        score += 4

    if max_vol_ratio > 3:
        score += 5

    # 高位放量阴线扣分
    range_high = max(highs[max(0, idx - lookback): idx + 1])
    for i in range(max(1, max(0, idx - 10)), idx + 1):
        if volumes[i] > avg_vol_20 * 2 and closes[i] < closes[i - 1]:
            if closes[i] > range_low * 1.3:
                score -= 10
                break

    return max(0, min(100, score))


# ── 盈亏比评分 ──────────────────────────────────────────


def score_risk_reward(rr_ratio: float, is_bubble: bool = False,
                      bubble_cfg: Optional[dict] = None) -> int:
    # 封顶RR在5:1用于评分，避免因止损过远导致虚高
    rr_ratio = min(rr_ratio, 5.0)
    if rr_ratio >= 5:
        score = 95
    elif rr_ratio >= 4:
        score = 85
    elif rr_ratio >= 3:
        score = 75
    elif rr_ratio >= 2:
        score = 65
    elif rr_ratio >= 1.5:
        score = 55
    elif rr_ratio >= 1:
        score = 40
    else:
        score = 20
    # 崩塌票评分封顶
    if is_bubble:
        cap = (bubble_cfg or {}).get("rr_score_cap", 55)
        score = min(score, cap)
    return score


# ── 信号识别 ──────────────────────────────────────────────


def identify_signal(rows: List[KLineRow], closes: List[float], volumes: List[float],
                    highs: List[float], lows: List[float], idx: int) -> Tuple[str, str, int]:
    """识别交易信号。

    Returns:
        (signal_type, signal_name, abnormal_idx)
        abnormal_idx: 最近一个异常放量日的索引，无则为 -1
    """
    if idx < 15:
        return "其他", "趋势疲弱", -1

    avg_vol_5 = sum(volumes[max(0, idx - 5): idx]) / min(5, idx) if idx > 0 else 1
    cur_vr = volumes[idx] / avg_vol_5 if avg_vol_5 > 0 else 1
    daily_chg = (closes[idx] - closes[idx - 1]) / closes[idx - 1] * 100 if idx > 0 else 0

    lookback = min(30, idx)
    avg_vol_lb = sum(volumes[max(0, idx - lookback): idx]) / lookback
    has_abnormal = False
    abnormal_idx = -1

    for i in range(max(0, idx - lookback), idx):
        vr = volumes[i] / avg_vol_lb if avg_vol_lb > 0 else 1
        if vr > 1.8 and (i == 0 or closes[i] > closes[i - 1]):
            has_abnormal = True
            abnormal_idx = i

    range_high = max(highs[max(0, idx - lookback): idx + 1])
    range_low = min(lows[max(0, idx - lookback): idx + 1])
    position = calc_position(closes[idx], range_high, range_low)

    # ── B2检测（优先） ──
    if has_abnormal and daily_chg >= 4.0 and cur_vr >= 1.5:
        if cur_vr >= 2.0:
            return "B2", "倍量起爆", abnormal_idx

        # 平行重炮
        for i in range(max(0, idx - 15), idx):
            vr = volumes[i] / avg_vol_lb if avg_vol_lb > 0 else 1
            if vr > 1.5 and abs(closes[i] - closes[idx]) / closes[idx] < 0.1:
                mid_min = min(closes[i + 1: idx]) if i + 1 < idx else closes[i]
                if mid_min < closes[i] * 0.97:
                    return "B2", "平行重炮", abnormal_idx

        # 跃跃欲试
        if lookback >= 15:
            rr = (range_high - range_low) / range_low * 100 if range_low > 0 else 100
            if rr < 15:
                return "B2", "跃跃欲试", abnormal_idx

        # 灾后重建
        if idx >= 3 and lows[idx - 2] < range_low * 1.02 and closes[idx] > closes[idx - 1]:
            return "B2", "灾后重建", abnormal_idx

        return "B2", "B2启动", abnormal_idx

    # ── B1检测 ──
    is_shrinking = cur_vr < 0.8
    if has_abnormal and is_shrinking and position < 65:
        pre_low = min(lows[max(0, abnormal_idx - 5): abnormal_idx + 1]) if abnormal_idx >= 0 else lows[0]

        # 连续缩量
        shrink_days = 0
        for i in range(idx, max(0, idx - 5), -1):
            vr_i = volumes[i] / (sum(volumes[max(0, i - 5): i]) / min(5, i)) if i > 0 else 1
            if vr_i < 0.8:
                shrink_days += 1
            else:
                break

        _, _, j_vals = calc_kdj(highs, lows, closes)
        j_val = j_vals[idx]

        # N型结构
        n_struct = False
        if abnormal_idx > 0:
            rise_high = max(highs[max(0, abnormal_idx - 3): abnormal_idx + 1])
            pre_rise_low = min(lows[max(0, abnormal_idx - 5): abnormal_idx])
            if pre_rise_low * 0.95 < closes[idx] < rise_high:
                n_struct = True

        if shrink_days >= 4 and j_val < -10 and n_struct:
            return "B1", "超级B1", abnormal_idx

        if n_struct or closes[idx] < range_low * 1.05:
            return "B1", "B1潜伏", abnormal_idx

        return "B1", "B1潜伏", abnormal_idx

    # ── 其他信号 ──
    if daily_chg > 0 and cur_vr > 1.2:
        return "其他", "反弹机会", abnormal_idx
    if position > 70:
        return "其他", "出货风险", abnormal_idx
    return "其他", "趋势疲弱", abnormal_idx


# ── 止损止盈 ──────────────────────────────────────────────


def find_prev_n_low(lows: List[float], highs: List[float],
                    current_idx: int, abnormal_idx: int,
                    lookback: int = 60) -> float:
    """找到上一个已完成N型结构的波段最低点。

    算法：在 abnormal_idx（当前N型峰值）之前搜索局部最低点(swing low)，
    取最近的作为上一个N型结构的波段最低点。

    Args:
        lows: 最低价序列
        highs: 最高价序列
        current_idx: 当前（入场日）索引
        abnormal_idx: 当前N型结构的放量日索引，-1 表示无
        lookback: 最大回溯天数

    Returns:
        上一个N型结构的波段最低价
    """
    # 以 abnormal_idx 为界，往前搜索上一个波段
    search_end = abnormal_idx if abnormal_idx > 0 else current_idx
    search_start = max(0, search_end - lookback)

    window = 5  # swing low 检测窗口
    swing_lows = []

    for i in range(search_start + window, search_end - window + 1):
        local_min = min(lows[i - window:i + window + 1])
        if lows[i] == local_min:
            swing_lows.append(lows[i])

    if swing_lows:
        # 取最近的 swing low（最后一个），即距离当前最近的波段低点
        return swing_lows[-1]

    # 找不到 swing low，退回搜索范围内的最低价
    return min(lows[search_start:search_end + 1])


def detect_bubble_crash(highs: List[float], lows: List[float],
                        closes: List[float], idx: int,
                        lookback: int = 30,
                        threshold: float = 2.0) -> Tuple[bool, float]:
    """检测高位崩塌：lookback内振幅超threshold倍且回落超30%。

    Returns:
        (is_bubble, amplitude_ratio)
    """
    lb = min(lookback, idx)
    if lb < 5:
        return False, 0.0
    recent_high = max(highs[max(0, idx - lb): idx + 1])
    recent_low = min(lows[max(0, idx - lb): idx + 1])
    if recent_low <= 0:
        return False, 0.0
    amplitude_ratio = recent_high / recent_low
    declined_pct = (recent_high - closes[idx]) / recent_high if recent_high > 0 else 0
    is_bubble = amplitude_ratio >= threshold and declined_pct > 0.30
    return is_bubble, round(amplitude_ratio, 2)


def calc_stop_target(rows: List[KLineRow], closes: List[float],
                     highs: List[float], lows: List[float],
                     method: str, idx: int,
                     abnormal_idx: int = -1,
                     bubble_cfg: Optional[dict] = None) -> Tuple[float, float, float, float, bool]:
    """计算止损价、紧止损价、目标价和盈亏比。

    Returns:
        (stop, stop_tight, target, rr_ratio, is_bubble)
        stop: 主止损价（B1=波段止损，B2=开盘价，其他=recent_low*0.97）
        stop_tight: 紧止损价（仅B1有效，当日低-0.05），其他为0
        target: 目标价
        rr_ratio: 盈亏比（基于主止损价计算）
        is_bubble: 是否为高位崩塌票
    """
    if idx < 5:
        return closes[idx] * 0.95, 0.0, closes[idx] * 1.10, 1.0, False

    lookback = min(30, idx)
    recent_low = min(lows[max(0, idx - lookback): idx + 1])
    recent_high = max(highs[max(0, idx - lookback): idx + 1])
    current = closes[idx]

    # 高位崩塌检测
    bc = bubble_cfg or {}
    is_bubble, _ = detect_bubble_crash(
        highs, lows, closes, idx,
        lookback=lookback,
        threshold=bc.get("gain_threshold", 2.0),
    )

    if method == "B1":
        stop_tight = round(lows[idx] - 0.05, 2)  # 第一档：当日低 - 5个价位
        n_low = find_prev_n_low(lows, highs, idx, abnormal_idx)
        stop = round(n_low, 2)                    # 第二档：N型结构最低点
        target = recent_high
        # 崩塌票：目标价降为斐波那契0.382反弹位
        if is_bubble:
            target = current + (recent_high - recent_low) * 0.382
    elif method == "B2":
        stop = rows[idx].open
        stop_tight = 0.0
        target = recent_high * 1.1
    else:
        stop = recent_low * 0.97
        stop_tight = 0.0
        target = (current + recent_high) / 2

    risk = current - stop
    reward = target - current
    rr = reward / risk if risk > 0 else 0
    return round(stop, 2), stop_tight, round(target, 2), round(rr, 2), is_bubble


# ── 信号加成 ──────────────────────────────────────────────


def signal_bonus(rows: List[KLineRow], closes: List[float], volumes: List[float],
                 highs: List[float], lows: List[float],
                 signal_type: str, signal_name: str, idx: int) -> int:
    bonus = 0

    if signal_type == "B1":
        avg_vol_5 = sum(volumes[max(0, idx - 5): idx]) / min(5, idx) if idx > 0 else 1
        vr = volumes[idx] / avg_vol_5 if avg_vol_5 > 0 else 1
        if vr < 0.7:
            bonus += 5

        if idx >= 3:
            shrink = 0
            for i in range(idx, max(0, idx - 5), -1):
                vr_i = volumes[i] / (sum(volumes[max(0, i - 5): i]) / min(5, i)) if i > 0 else 1
                if vr_i < 0.8:
                    shrink += 1
            if shrink >= 3:
                bonus += 3

        if signal_name == "超级B1":
            bonus += 8

    elif signal_type == "B2":
        daily = (closes[idx] - closes[idx - 1]) / closes[idx - 1] * 100 if idx > 0 else 0
        avg_vol_5 = sum(volumes[max(0, idx - 5): idx]) / min(5, idx) if idx > 0 else 1
        vr = volumes[idx] / avg_vol_5 if avg_vol_5 > 0 else 1

        if daily >= 4:
            bonus += 3
        if vr >= 1.5:
            bonus += 5
        if vr >= 2.0:
            bonus += 3
        if rows[idx].close >= rows[idx].high * 0.995:
            bonus += 5
        if signal_name in ("平行重炮", "跃跃欲试", "灾后重建", "倍量起爆"):
            bonus += 5

    return bonus


# ── 评级/判定 ──────────────────────────────────────────────


def get_grade(total: float) -> str:
    if total >= 90:
        return "S"
    elif total >= 80:
        return "A"
    elif total >= 75:
        return "B+"
    elif total >= 70:
        return "B"
    elif total >= 60:
        return "C"
    else:
        return "D"


def get_verdict(total: float, vol_score: int, abnormal_score: int,
                trend_class: str = "震荡", config: Optional[dict] = None,
                is_descending: bool = False) -> str:
    """判定 PASS/WATCH/FAIL，FAIL 带原因。"""
    force_fail = (config or {}).get("force_fail", {})
    thresholds = (config or {}).get("thresholds", {})

    vol_threshold = force_fail.get("volume_below", 40)
    abn_threshold = force_fail.get("abnormal_below", 30)
    pass_threshold = thresholds.get("pass", 75)
    watch_threshold = thresholds.get("watch", 60)

    # 下跌N型强制FAIL
    if is_descending:
        return "FAIL(下降N型)"

    # 硬性门槛（优先级从高到低，命中即返回）
    if vol_score < vol_threshold:
        return "FAIL(量价差)"
    if abnormal_score < abn_threshold:
        return "FAIL(无异动)"

    if total >= pass_threshold:
        return "PASS"
    elif total >= watch_threshold:
        return "WATCH"
    return "FAIL(总分不足)"


# ── 单只评分主函数 ────────────────────────────────────────


def rate_one(filepath: Path, weights: dict, config: Optional[dict] = None) -> Optional[RatingResult]:
    rows = read_csv(filepath)
    if len(rows) < 20:
        logger.warning("%s 数据不足20条，跳过", filepath.name)
        return None

    closes = [r.close for r in rows]
    volumes = [r.volume for r in rows]
    highs = [r.high for r in rows]
    lows = [r.low for r in rows]

    idx = len(rows) - 1

    ma5 = calc_ma(closes, 5)
    ma10 = calc_ma(closes, 10)
    ma20 = calc_ma(closes, 20)

    # ── 周线分析（七步法第一步：周线筛选N型结构） ──
    weekly_cfg = (config or {}).get("weekly", {})
    weekly_enabled = weekly_cfg.get("enabled", True)
    trend_class = "震荡"

    if weekly_enabled:
        weekly_rows = daily_to_weekly(rows)
        if len(weekly_rows) >= 20:
            w_closes = [r.close for r in weekly_rows]
            w_periods = weekly_cfg.get("ma_periods", [5, 10, 20])
            w_ma = {p: calc_ma(w_closes, p) for p in w_periods}
            w_idx = len(weekly_rows) - 1
            trend_class = classify_trend(
                w_closes,
                w_ma[w_periods[0]], w_ma[w_periods[1]], w_ma[w_periods[2]],
                w_idx,
            )
        else:
            # 周线数据不足，降级为日线分类
            trend_class = classify_trend(closes, ma5, ma10, ma20, idx)
    else:
        trend_class = classify_trend(closes, ma5, ma10, ma20, idx)

    lookback = min(60, idx)
    range_high = max(highs[max(0, idx - lookback): idx + 1])
    range_low = min(lows[max(0, idx - lookback): idx + 1])
    position_pct = calc_position(closes[idx], range_high, range_low)

    avg_vol_5 = sum(volumes[max(0, idx - 5): idx]) / min(5, idx)
    vol_ratio = volumes[idx] / avg_vol_5 if avg_vol_5 > 0 else 1.0

    # 四维度评分
    s_trend = score_trend(closes, ma5, ma10, ma20, idx)
    s_pos = score_position(closes[idx], position_pct, range_high)
    s_vol = score_volume(volumes, closes, idx, ma20=ma20)
    s_abn = score_abnormal(closes, volumes, highs, lows, idx)

    # 新维度: 上涨N型回调到位 + 图形完美度
    s_n_type, n_type_details = score_n_type_pullback(
        closes, highs, lows, volumes, ma20, idx
    )
    s_chart = score_chart_perfection(closes, highs, lows, volumes, idx)

    # KDJ评分维度
    _, _, j_vals_kdj = calc_kdj(highs, lows, closes)
    s_kdj = score_kdj(j_vals_kdj, idx)

    # 图形完美度门槛: N型高分但图形差→说明回调不规整，封顶N型
    if s_n_type > 85 and s_chart < 40:
        s_n_type = 70

    # 新信号检测: 地量 + 止跌K线
    ground_vol, vol_ground_ratio = detect_ground_volume(volumes, idx)
    opens = [r.open for r in rows]
    reversal_detected, reversal_pattern = detect_bottom_reversal_candle(
        opens, closes, highs, lows, idx
    )

    # 下跌N型检测
    descending = is_descending_n_type(highs, lows, closes, ma20, idx)

    # 信号识别
    sig_type, sig_name, abnormal_idx = identify_signal(rows, closes, volumes, highs, lows, idx)

    # 止损目标
    bubble_cfg = config.get("bubble_crash", {}) if config else {}
    stop, stop_tight, target, rr_ratio, is_bubble = calc_stop_target(
        rows, closes, highs, lows, sig_type, idx,
        abnormal_idx=abnormal_idx, bubble_cfg=bubble_cfg
    )

    # B1双止损盈亏比评分
    rr_tight = 0.0
    rr_normal = rr_ratio
    if sig_type == "B1" and stop_tight > 0 and closes[idx] > stop_tight:
        # 紧止损盈亏比
        rr_tight = (target - closes[idx]) / (closes[idx] - stop_tight)
        # 常规止损盈亏比（已有rr_ratio）
        rr_normal = rr_ratio
        # 综合：紧止损权重0.6 + 常规止损权重0.4
        rr_final = max(rr_tight * 0.6, rr_normal * 0.4)
        s_rr = score_risk_reward(rr_final, is_bubble, bubble_cfg)
        rr_ratio = round(rr_final, 2)
        rr_tight = round(rr_tight, 2)
        rr_normal = round(rr_normal, 2)
    else:
        s_rr = score_risk_reward(rr_ratio, is_bubble, bubble_cfg)

    # 信号加成
    bonus_raw = signal_bonus(rows, closes, volumes, highs, lows, sig_type, sig_name, idx)

    # 地量 + 止跌K线加成
    if ground_vol:
        bonus_raw += 5
    if reversal_detected:
        bonus_raw += 5
    # 超级N型模式: N型分>90 + 地量 + 止跌K线
    if s_n_type > 90 and ground_vol and reversal_detected:
        bonus_raw += 8

    # B1到位加成: 仅限多头控盘周线 + 有底部信号
    slope20 = calc_ma_slope(ma20, idx, 5) if ma20[idx] is not None else 0
    has_bottom_signal = ground_vol or reversal_detected or s_chart >= 45

    if trend_class == "多头控盘" and has_bottom_signal:
        if s_n_type >= 90:
            bonus_raw += 10  # 极强N型 + 止跌确认
        elif s_n_type >= 80:
            bonus_raw += 6   # 强N型 + 止跌确认
        elif s_n_type >= 70:
            bonus_raw += 3   # N型 + 止跌确认

    # 70%保底 + 30%受周线趋势影响
    w_mult = weekly_trend_multiplier(trend_class)
    bonus = round(bonus_raw * 0.7 + bonus_raw * 0.3 * w_mult)
    bonus = min(8, bonus)

    # 周线趋势分类分
    s_weekly = classify_trend_score(trend_class)

    # ── 炒作过度惩罚 ──
    # 主力建仓太明显(abnormal高) = 机会可能已过
    overhyped_penalty = 0
    if s_abn > 85:
        overhyped_penalty += 8   # 基础惩罚: 建仓太明显
        if position_pct > 65:
            overhyped_penalty += 8
            if position_pct > 75:
                overhyped_penalty += 5
        if s_chart < 55:
            overhyped_penalty += 5
        if s_n_type > 90:
            overhyped_penalty += 5
        overhyped_penalty = min(25, overhyped_penalty)

    # 趋势衰退惩罚: 建仓明显但MA20已下行 → 可能是出货而非建仓
    if s_abn > 90 and slope20 < 0:
        overhyped_penalty += 15

    # 出货风险信号惩罚
    if sig_name == "出货风险":
        overhyped_penalty += 10

    # 高位崩塌惩罚
    if is_bubble:
        overhyped_penalty += bubble_cfg.get("penalty", 10)

    # 加权总分
    total = (
        s_trend * weights.get("trend", 0.05)
        + s_weekly * weights.get("weekly_trend", 0.05)
        + s_pos * weights.get("position", 0.05)
        + s_vol * weights.get("volume", 0.05)
        + s_abn * weights.get("abnormal", 0.05)
        + s_n_type * weights.get("n_type_pullback", 0.45)
        + s_chart * weights.get("chart_perfection", 0.15)
        + s_rr * weights.get("risk_reward", 0.10)
        + s_kdj * weights.get("kdj", 0.05)
        + bonus
        - overhyped_penalty
    )
    total = max(0.0, min(100.0, round(total, 1)))

    verdict = get_verdict(total, s_vol, s_abn, trend_class=trend_class,
                          config=config, is_descending=descending)
    grade = get_grade(total)

    change_pct = (closes[idx] - closes[idx - 1]) / closes[idx - 1] * 100 if idx > 0 else 0

    # 点评
    parts = []
    parts.append(trend_class)
    parts.append("趋势好" if s_trend >= 70 else ("趋势弱" if s_trend < 50 else "趋势一般"))
    parts.append("低位" if position_pct < 40 else ("高位" if position_pct > 70 else "中位"))
    parts.append("量价健康" if s_vol >= 70 else ("量价恶化" if s_vol < 50 else "量价中性"))
    parts.append("主力建仓明显" if s_abn >= 70 else ("无建仓迹象" if s_abn < 40 else "有一定异动"))
    parts.append(f"盈亏比{rr_ratio}:1")
    if is_bubble:
        parts.append("前期翻倍回调(警惕)")

    return RatingResult(
        code=filepath.stem,
        close=closes[idx],
        change_pct=round(change_pct, 2),
        vol_ratio=round(vol_ratio, 2),
        position_pct=round(position_pct, 1),
        trend=s_trend,
        weekly_trend=s_weekly,
        position=s_pos,
        volume=s_vol,
        abnormal=s_abn,
        n_type=s_n_type,
        chart_perfect=s_chart,
        rr_score=s_rr,
        kdj=s_kdj,
        bonus=bonus,
        total=total,
        grade=grade,
        verdict=verdict,
        signal_type=sig_type,
        signal_name=sig_name,
        trend_class=trend_class,
        stop=stop,
        stop_tight=stop_tight,
        target=target,
        rr_ratio=rr_ratio,
        rr_tight=rr_tight,
        rr_normal=rr_normal,
        comment="，".join(parts),
    )


# ── 批量评分 ──────────────────────────────────────────────


def rate_batch(data_dir: Path, config: Optional[dict] = None) -> List[RatingResult]:
    """批量评分目录下所有CSV文件"""
    if config is None:
        config = load_config()
    weights = config.get("weights", DEFAULT_WEIGHTS)

    csv_files = sorted(data_dir.glob("*.csv"))
    csv_files = [f for f in csv_files if not f.name.startswith("rating_report")]

    if not csv_files:
        logger.error("目录下未找到CSV文件: %s", data_dir)
        return []

    # Pre-fetch industry data for all codes
    from pipeline.industry import prefetch_industries
    all_codes = [f.stem for f in csv_files]
    industry_map = prefetch_industries(all_codes)

    logger.info("开始评分 %d 只股票", len(csv_files))

    results: List[RatingResult] = []
    for f in csv_files:
        r = rate_one(f, weights, config=config)
        if r:
            # Inject industry from pre-fetched map
            ind = industry_map.get(r.code, {"industry": "未知", "sub_industry": ""})
            r.industry = ind["industry"]
            r.sub_industry = ind["sub_industry"]
            results.append(r)

    results.sort(key=lambda x: x.total, reverse=True)

    rank = 1
    for i, r in enumerate(results):
        if i > 0 and r.total < results[i - 1].total:
            rank = i + 1
        r.rank = rank

    return results


# ── 报告输出 ──────────────────────────────────────────────


def generate_reports(results: List[RatingResult], data_dir: Path,
                     weights: dict) -> Tuple[Path, Path]:
    """生成CSV和JSON报告，返回两个文件路径"""
    now = datetime.now()
    today_str = now.strftime("%Y%m%d")
    now_str = now.strftime("%Y-%m-%d %H:%M")
    hhmm = now.strftime("%H%M")

    # CSV
    csv_path = data_dir / f"rating_report_{today_str}.csv"
    with open(csv_path, "w", newline="", encoding="utf-8-sig") as f:
        writer = csv.writer(f)
        writer.writerow([
            "排名", "代码", "行业", "细分行业", "收盘价", "涨跌幅%", "量比", "位置%",
            "趋势结构", "周线趋势", "价格位置", "量价行为", "前期异动",
            "N型回调", "图形完美度", "盈亏比得分", "KDJ",
            "总分", "评级", "判定", "战法", "信号", "波段方式",
            "止损价", "目标价", "盈亏比", "点评",
        ])
        for r in results:
            chg = f"+{r.change_pct}" if r.change_pct > 0 else f"{r.change_pct}"
            writer.writerow([
                r.rank, r.code, r.industry, r.sub_industry, r.close, chg, r.vol_ratio,
                r.position_pct, r.trend, r.weekly_trend, r.position, r.volume,
                r.abnormal, r.n_type, r.chart_perfect, r.rr_score, r.kdj,
                r.total, r.grade,
                r.verdict, r.signal_type, r.signal_name, r.trend_class,
                r.stop, r.target, f"{r.rr_ratio}:1", r.comment,
            ])

    # JSON
    json_path = data_dir / f"rating_report_{today_str}_{hhmm}.json"
    pass_n = sum(1 for r in results if r.verdict == "PASS")
    watch_n = sum(1 for r in results if r.verdict == "WATCH")
    fail_n = sum(1 for r in results if r.verdict.startswith("FAIL"))
    b1_n = sum(1 for r in results if r.signal_type == "B1")
    b2_n = sum(1 for r in results if r.signal_type == "B2")
    other_n = sum(1 for r in results if r.signal_type == "其他")

    json_data = {
        "generate_time": now_str,
        "weights": weights,
        "total": len(results),
        "summary": {
            "pass": pass_n, "watch": watch_n, "fail": fail_n,
            "b1": b1_n, "b2": b2_n, "other": other_n,
        },
        "results": [{
            "rank": r.rank, "code": r.code, "industry": r.industry, "sub_industry": r.sub_industry,
            "close": r.close,
            "change_pct": r.change_pct, "vol_ratio": r.vol_ratio,
            "position_pct": r.position_pct,
            "scores": {
                "trend": r.trend, "weekly_trend": r.weekly_trend,
                "position": r.position,
                "volume": r.volume, "abnormal": r.abnormal,
                "n_type_pullback": r.n_type, "chart_perfection": r.chart_perfect,
                "risk_reward": r.rr_score, "kdj": r.kdj, "bonus": r.bonus,
            },
            "total": r.total, "grade": r.grade, "verdict": r.verdict,
            "signal_type": r.signal_type, "signal_name": r.signal_name,
            "trend_class": r.trend_class,
            "stop": r.stop, "target": r.target,
            "risk_reward_ratio": r.rr_ratio,
            "rr_tight": r.rr_tight,
            "rr_normal": r.rr_normal,
            "comment": r.comment,
        } for r in results],
    }

    with open(json_path, "w", encoding="utf-8") as f:
        json.dump(json_data, f, ensure_ascii=False, indent=2)

    return csv_path, json_path


def print_summary(results: List[RatingResult]) -> None:
    """终端输出汇总表"""
    now_str = datetime.now().strftime("%Y-%m-%d %H:%M")
    pass_n = sum(1 for r in results if r.verdict == "PASS")
    watch_n = sum(1 for r in results if r.verdict == "WATCH")
    fail_n = sum(1 for r in results if r.verdict.startswith("FAIL"))
    b1_n = sum(1 for r in results if r.signal_type == "B1")
    b2_n = sum(1 for r in results if r.signal_type == "B2")
    other_n = sum(1 for r in results if r.signal_type == "其他")

    print(f"\n{'=' * 110}")
    print(f"Z哥战法评分报告 | {now_str} | 共{len(results)}只")
    print(f"判定: PASS={pass_n}  WATCH={watch_n}  FAIL={fail_n}")
    print(f"战法: B1={b1_n}  B2={b2_n}  其他={other_n}")
    print(f"{'=' * 110}")
    print(
        f"{'排名':>4} {'代码':>8} {'行业':>10} {'收盘':>8} {'涨幅%':>7} "
        f"{'总分':>6} {'评级':>4} {'判定':>14} {'波段方式':>8} {'战法':>4} {'信号':>8} {'盈亏比':>7}"
    )
    print("-" * 110)

    for r in results:
        chg = f"+{r.change_pct}" if r.change_pct > 0 else f"{r.change_pct}"
        print(
            f"{r.rank:>4} {r.code:>8} {r.industry:>10} {r.close:>8.2f} {chg:>7} "
            f"{r.total:>6.1f} {r.grade:>4} {r.verdict:>14} {r.trend_class:>8} "
            f"{r.signal_type:>4} {r.signal_name:>8} {r.rr_ratio}:1"
        )


# ── CLI入口 ──────────────────────────────────────────────


def _compute_summary(results: List[RatingResult]) -> dict:
    """从评分结果计算统计摘要。"""
    pass_n = sum(1 for r in results if r.verdict == "PASS")
    watch_n = sum(1 for r in results if r.verdict == "WATCH")
    fail_n = sum(1 for r in results if r.verdict.startswith("FAIL"))
    b1_n = sum(1 for r in results if r.signal_type == "B1")
    b2_n = sum(1 for r in results if r.signal_type == "B2")
    other_n = sum(1 for r in results if r.signal_type == "其他")
    return {
        "pass": pass_n, "watch": watch_n, "fail": fail_n,
        "b1": b1_n, "b2": b2_n, "other": other_n,
    }


def run_rating(data_dir: Path, config_path: Optional[Path] = None) -> Optional[dict]:
    """执行评分并生成报告。

    Returns:
        dict with keys: csv_path, json_path, results, config, weights, summary
        或 None（评分失败时）
    """
    config = load_config(config_path or _CONFIG_PATH)
    weights = config.get("weights", DEFAULT_WEIGHTS)

    if data_dir.is_file():
        result = rate_one(data_dir, weights, config=config)
        if result is None:
            print("评分失败：数据不足")
            return None
        # Inject industry for single-file path
        from pipeline.industry import get_industry
        ind = get_industry(result.code)
        result.industry = ind["industry"]
        result.sub_industry = ind["sub_industry"]
        results = [result]
        report_dir = data_dir.parent
    elif data_dir.is_dir():
        results = rate_batch(data_dir, config)
        report_dir = data_dir
    else:
        print(f"路径不存在: {data_dir}")
        return None

    if not results:
        print("无评分结果")
        return None

    print_summary(results)
    csv_path, json_path = generate_reports(results, report_dir, weights)
    print(f"\nCSV报告已保存: {csv_path}")
    print(f"JSON报告已保存: {json_path}")

    summary = _compute_summary(results)
    return {
        "csv_path": csv_path,
        "json_path": json_path,
        "results": results,
        "config": config,
        "weights": weights,
        "summary": summary,
    }


def main():
    import argparse

    parser = argparse.ArgumentParser(description="Z哥战法股票批量评分")
    parser.add_argument(
        "path",
        nargs="?",
        default=str(_PROJECT_ROOT / "data" / "raw"),
        help="CSV文件或目录路径（默认: data/raw/）",
    )
    parser.add_argument(
        "-c", "--config",
        default=str(_CONFIG_PATH),
        help="配置文件路径",
    )
    args = parser.parse_args()

    result = run_rating(Path(args.path), Path(args.config) if args.config else None)
    if result is None:
        sys.exit(1)


if __name__ == "__main__":
    main()
