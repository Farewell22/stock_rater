"""
brick_rater.py — 砖型图评分引擎

支持两种模式：
  - 积极模式 (aggressive)：对输入标的多维度评分排序
  - 保守模式 (conservative)：八道关卡筛选 + 评分

CLI 使用:
  python -m pipeline.brick_rater /path/to/csv_dir --mode aggressive
  python -m pipeline.brick_rater /path/to/000423.csv --mode conservative
"""
from __future__ import annotations

import argparse
import logging
import sys
from dataclasses import dataclass, field, asdict
from pathlib import Path
from typing import Any, List, Optional, Tuple

import numpy as np
import pandas as pd
import yaml

if __name__ == "__main__" and __package__ is None:
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from pipeline.brick_indicator import (
    compute_brick_chart,
    compute_brick_growth,
    compute_upper_shadow_ratio,
    compute_zx_lines,
    compute_weekly_ma_bull,
    find_first_red_brick_idx,
    green_run,
)

_PROJECT_ROOT = Path(__file__).resolve().parent.parent
_CONFIG_PATH = _PROJECT_ROOT / "config" / "brick_rater.yaml"

logger = logging.getLogger("brick_rater")

# ── 默认配置 ──────────────────────────────────────────────

DEFAULT_CONFIG = {
    "brick": {
        "n": 4, "m1": 4, "m2": 6, "m3": 6, "t": 4.0,
        "shift1": 90.0, "shift2": 100.0,
        "sma_w1": 1, "sma_w2": 1, "sma_w3": 1,
    },
    "mode": "aggressive",
    "preselect": {
        "daily_return_threshold": 0.20,
        "brick_growth_ratio": 0.5,
        "min_prior_green_bars": 1,
    },
    "zxdq": {
        "zxdq_ratio": 1.47,
        "zxdq_span": 10,
        "require_zxdq_gt_zxdkx": True,
        "m1": 14, "m2": 28, "m3": 57, "m4": 114,
    },
    "weekly": {
        "require_weekly_ma_bull": True,
        "ma_short": 5, "ma_mid": 10, "ma_long": 20,
    },
    "kline_pattern": {
        "shadow_fail_threshold": 2.0,
        "shadow_warn_threshold": 1.0,
    },
    "weights": {
        "brick_growth": 0.35,
        "brick_height": 0.15,
        "green_run": 0.12,
        "zxdq_position": 0.08,
        "weekly_trend": 0.12,
        "kline_pattern": 0.18,
    },
    "thresholds": {
        "pass": 75,
        "watch": 60,
    },
}


# ── 数据结构 ──────────────────────────────────────────────


@dataclass
class BrickRatingResult:
    """砖型图评分结果"""
    rank: int = 0
    code: str = ""
    name: str = ""
    industry: str = ""
    sub_industry: str = ""

    # 砖型图指标
    brick_latest: float = 0.0      # brick[-1]
    brick_prev: float = 0.0        # brick[-2]
    brick_growth: float = 0.0      # brick[-1] / |brick[-2]|
    green_run: int = 0             # 连续绿柱数

    # 关卡状态（保守模式）
    check_results: dict = field(default_factory=dict)  # {"check_name": True/False}
    checks_passed: int = 0
    checks_total: int = 0

    # 各维度评分
    score_brick_growth: int = 0
    score_brick_height: int = 0
    score_green_run: int = 0
    score_zxdq: int = 0
    score_weekly: int = 0
    bonus: int = 0

    # K线形态
    score_kline: int = 0
    upper_shadow_ratio: float = 0.0
    first_red_brick_idx: int = -1

    # 总体
    total: float = 0.0
    grade: str = "C"
    verdict: str = "FAIL"

    # 附加信息
    change_pct: float = 0.0
    close_price: float = 0.0
    comment: str = ""


# ── 配置加载 ──────────────────────────────────────────────


def load_config(config_path: Path = _CONFIG_PATH) -> dict:
    if not config_path.exists():
        return DEFAULT_CONFIG
    with open(config_path, "r", encoding="utf-8") as f:
        cfg = yaml.safe_load(f) or {}
    # 合并默认值，缺失的键用默认值
    merged = DEFAULT_CONFIG.copy()
    merged.update(cfg)
    for section in DEFAULT_CONFIG:
        if section in cfg and isinstance(DEFAULT_CONFIG[section], dict):
            merged[section].update(cfg[section])
    return merged


# =============================================================================
# 评分维度函数
# =============================================================================


def _score_brick_growth_val(brick_growth: float) -> int:
    if not np.isfinite(brick_growth) or brick_growth <= 0:
        return 0
    if brick_growth >= 3.0:
        return 100
    if brick_growth >= 2.0:
        return 90
    if brick_growth >= 1.5:
        return 80
    if brick_growth >= 1.0:
        return 65
    if brick_growth >= 0.5:
        return 50
    return 30


def _score_brick_height_val(brick_latest: float, all_bricks: np.ndarray) -> int:
    """基于 trailing 60 日红柱百分位评分"""
    if brick_latest <= 0 or not np.isfinite(brick_latest):
        return 0
    recent = np.abs(all_bricks[all_bricks > 0])
    if len(recent) < 5:
        return 40
    pct = np.sum(recent <= abs(brick_latest)) / len(recent)
    if pct >= 0.90:
        return 100
    if pct >= 0.75:
        return 80
    if pct >= 0.50:
        return 60
    return 40


def _score_green_run_val(green_run_count: int) -> int:
    if green_run_count >= 5:
        return 100
    if green_run_count >= 3:
        return 85
    if green_run_count >= 2:
        return 70
    if green_run_count >= 1:
        return 55
    return 30


def _score_zxdq_position(close: float, zxdq: float) -> int:
    if zxdq <= 0 or not np.isfinite(zxdq) or not np.isfinite(close):
        return 50
    ratio = close / zxdq
    if ratio < 0.95:
        return 90
    if ratio < 1.00:
        return 75
    if ratio < 1.10:
        return 60
    if ratio < 1.20:
        return 40
    return 20


def _score_weekly_trend(is_bull: bool) -> int:
    return 90 if is_bull else 55


def _score_kline_pattern(
    upper_shadow_ratio: float, config: dict
) -> Tuple[int, str]:
    """K线形态评分。返回 (score, status)，status: "ok" | "warn" | "fail" """
    kline_cfg = config.get("kline_pattern", {})
    fail_th = kline_cfg.get("shadow_fail_threshold", 2.0)
    warn_th = kline_cfg.get("shadow_warn_threshold", 1.0)

    if not np.isfinite(upper_shadow_ratio) or upper_shadow_ratio < 0:
        return 50, "ok"

    if upper_shadow_ratio >= fail_th:
        return 0, "fail"
    if upper_shadow_ratio >= warn_th:
        return 30, "warn"
    if upper_shadow_ratio >= 0.5:
        return 60, "ok"
    if upper_shadow_ratio >= 0.2:
        return 80, "ok"
    return 100, "ok"


def _get_bonus(scores: dict) -> int:
    """积极模式加分"""
    bonus = 0
    if scores.get("brick_growth", 0) >= 80 and scores.get("green_run", 0) >= 70:
        bonus += 5
    if scores.get("weekly_trend", 0) == 90:
        bonus += 3
    return bonus


def _get_grade(total: float) -> str:
    if total >= 90:
        return "S"
    if total >= 80:
        return "A"
    if total >= 75:
        return "B+"
    if total >= 70:
        return "B"
    if total >= 60:
        return "C"
    return "D"


# =============================================================================
# 积极模式评分
# =============================================================================


def _compute_all_indicators(
    df: pd.DataFrame, config: dict
) -> Tuple[pd.Series, np.ndarray, pd.Series, pd.Series, int]:
    """计算所有砖型图指标，返回 (brick, brick_growth_arr, zxdq, weekly_bull, first_red_brick_idx)"""
    brick_cfg = config["brick"]
    brick = compute_brick_chart(
        df,
        n=brick_cfg["n"], m1=brick_cfg["m1"], m2=brick_cfg["m2"], m3=brick_cfg["m3"],
        t=brick_cfg["t"], shift1=brick_cfg["shift1"], shift2=brick_cfg["shift2"],
        sma_w1=brick_cfg.get("sma_w1", 1),
        sma_w2=brick_cfg.get("sma_w2", 1),
        sma_w3=brick_cfg.get("sma_w3", 1),
    )

    # 知行线
    zxdq_cfg = config["zxdq"]
    zxdq, _ = compute_zx_lines(
        df, m1=zxdq_cfg["m1"], m2=zxdq_cfg["m2"], m3=zxdq_cfg["m3"], m4=zxdq_cfg["m4"],
        zxdq_span=zxdq_cfg["zxdq_span"],
    )

    # 周线多头
    weekly_cfg = config["weekly"]
    weekly_bull = compute_weekly_ma_bull(
        df, ma_periods=(weekly_cfg["ma_short"], weekly_cfg["ma_mid"], weekly_cfg["ma_long"])
    )

    # brick_growth 序列
    bv = brick.to_numpy(dtype=float)
    bp = np.empty_like(bv)
    bp[0] = np.nan
    bp[1:] = bv[:-1]
    abp = np.abs(bp)
    safe = np.where(abp > 0, abp, 1.0)
    brick_growth_arr = np.where(abp > 0, bv / safe, bv)

    first_red_idx = find_first_red_brick_idx(brick)
    return brick, brick_growth_arr, zxdq, weekly_bull, first_red_idx


def rate_aggressive(
    df: pd.DataFrame, config: dict
) -> BrickRatingResult:
    """积极模式：多维度评分"""
    result = BrickRatingResult()
    if df is None or df.empty or len(df) < 15:
        result.verdict = "FAIL(数据不足)"
        return result

    close = df["close"].to_numpy(dtype=float)
    result.close_price = float(close[-1])
    result.change_pct = (close[-1] / close[-2] - 1) * 100 if len(close) >= 2 else 0.0

    # 计算指标
    brick, brick_growth_arr, zxdq_s, weekly_bull_s, first_red_idx = _compute_all_indicators(df, config)

    bv = brick.to_numpy(dtype=float)
    result.brick_latest = float(bv[-1])
    result.brick_prev = float(bv[-2]) if len(bv) >= 2 else 0.0
    result.brick_growth = compute_brick_growth(df, brick_col="brick")
    if result.brick_growth is None or not np.isfinite(result.brick_growth):
        result.brick_growth = 0.0

    # 连续绿柱数
    gr_arr = green_run(bv)
    result.green_run = int(gr_arr[-1])

    # 各维度评分
    scores = {}
    scores["brick_growth"] = _score_brick_growth_val(result.brick_growth)
    scores["brick_height"] = _score_brick_height_val(result.brick_latest, bv)
    scores["green_run"] = _score_green_run_val(result.green_run)

    zxdq_val = float(zxdq_s.iloc[-1]) if not zxdq_s.empty and pd.notna(zxdq_s.iloc[-1]) else float("nan")
    scores["zxdq_position"] = _score_zxdq_position(float(close[-1]), zxdq_val)

    weekly_bull_val = bool(weekly_bull_s.iloc[-1]) if not weekly_bull_s.empty else False
    scores["weekly_trend"] = _score_weekly_trend(weekly_bull_val)

    # K线形态
    result.first_red_brick_idx = first_red_idx
    result.upper_shadow_ratio = compute_upper_shadow_ratio(df, first_red_idx)
    scores["kline_pattern"], kline_status = _score_kline_pattern(
        result.upper_shadow_ratio, config
    )

    result.score_brick_growth = scores["brick_growth"]
    result.score_brick_height = scores["brick_height"]
    result.score_green_run = scores["green_run"]
    result.score_zxdq = scores["zxdq_position"]
    result.score_weekly = scores["weekly_trend"]
    result.score_kline = scores["kline_pattern"]

    # 加权总分
    w = config["weights"]
    total = (
        scores["brick_growth"] * w.get("brick_growth", 0.35)
        + scores["brick_height"] * w.get("brick_height", 0.15)
        + scores["green_run"] * w.get("green_run", 0.12)
        + scores["zxdq_position"] * w.get("zxdq_position", 0.08)
        + scores["weekly_trend"] * w.get("weekly_trend", 0.12)
        + scores["kline_pattern"] * w.get("kline_pattern", 0.18)
    )

    # Bonus
    result.bonus = _get_bonus(scores)
    total += result.bonus
    result.total = max(0.0, min(100.0, round(total, 1)))

    # 等级 & 判定
    result.grade = _get_grade(result.total)
    t = config["thresholds"]
    if kline_status == "fail":
        result.verdict = "FAIL(上影线过长)"
    elif result.total >= t["pass"] and result.brick_growth > 0:
        result.verdict = "PASS"
    elif result.total >= t["watch"]:
        result.verdict = "WATCH"
    else:
        result.verdict = "FAIL"

    # 评语
    parts = []
    if result.brick_growth > 0:
        parts.append(f"砖增长:{result.brick_growth:.2f}")
    if result.green_run > 0:
        parts.append(f"连绿:{result.green_run}日")
    parts.append(f"红柱:{result.brick_latest:.1f}")
    if weekly_bull_val:
        parts.append("周线多头")
    if kline_status == "fail":
        parts.append(f"上影线过长({result.upper_shadow_ratio:.2f})")
    elif kline_status == "warn":
        parts.append(f"上影线偏长({result.upper_shadow_ratio:.2f})")
    result.comment = "; ".join(parts)

    return result


# =============================================================================
# 保守模式（八道关卡）
# =============================================================================


def _check_daily_return(close: np.ndarray, threshold: float) -> Tuple[bool, str]:
    """关卡1：今日涨幅限制"""
    if len(close) < 2:
        return False, "涨幅:数据不足"
    chg = close[-1] / close[-2] - 1
    if chg >= threshold:
        return False, f"涨幅:{chg*100:.1f}%≥{threshold*100:.0f}%"
    return True, ""


def _check_today_red(brick_vals: np.ndarray) -> Tuple[bool, str]:
    """关卡2：今日红柱"""
    if len(brick_vals) < 1:
        return False, "红柱:数据不足"
    if brick_vals[-1] <= 0:
        return False, f"无红柱({brick_vals[-1]:.2f})"
    return True, ""


def _check_yesterday_green(brick_vals: np.ndarray) -> Tuple[bool, str]:
    """关卡3：昨日绿柱"""
    if len(brick_vals) < 2:
        return False, "绿柱:数据不足"
    if brick_vals[-2] >= 0:
        return False, f"昨日非绿柱({brick_vals[-2]:.2f})"
    return True, ""


def _check_rebound_strength(brick_vals: np.ndarray, ratio: float) -> Tuple[bool, str]:
    """关卡4：反弹力度"""
    if len(brick_vals) < 2:
        return False, "反弹:数据不足"
    b0, b1 = brick_vals[-1], brick_vals[-2]
    if not (b0 > 0 and b1 < 0):
        return False, "反弹:非红绿柱组合"
    if b0 < ratio * abs(b1):
        return False, f"反弹:红柱{b0:.2f}<{ratio}×|绿柱{b1:.2f}|"
    return True, ""


def _check_green_run(brick_vals: np.ndarray, min_green: int) -> Tuple[bool, str]:
    """关卡5：连续绿柱数"""
    gr = int(green_run(brick_vals)[-1])
    if gr < min_green:
        return False, f"连绿:{gr}日<{min_green}日"
    return True, ""


def _check_zxdq_ratio(close_val: float, zxdq_val: float, ratio: float) -> Tuple[bool, str]:
    """关卡6（可选）：close < zxdq × ratio"""
    if not np.isfinite(zxdq_val) or zxdq_val <= 0:
        return False, "ZXDQ:值无效"
    ratio_actual = close_val / zxdq_val
    if ratio_actual >= ratio:
        return False, f"价/ZXDQ:{ratio_actual:.2f}≥{ratio}"
    return True, ""


def _check_zxdq_gt_zxdkx(zxdq_val: float, zxdkx_val: float) -> Tuple[bool, str]:
    """关卡7（可选）：zxdq > zxdkx"""
    if not np.isfinite(zxdq_val) or not np.isfinite(zxdkx_val):
        return False, "ZX线:值无效"
    if zxdq_val <= zxdkx_val:
        return False, f"ZXDQ({zxdq_val:.2f})≤ZXDKX({zxdkx_val:.2f})"
    return True, ""


def _check_weekly_bull(weekly_bull_val: bool) -> Tuple[bool, str]:
    """关卡8（可选）：周线多头"""
    if not weekly_bull_val:
        return False, "周线非多头"
    return True, ""


def rate_conservative(
    df: pd.DataFrame, config: dict
) -> BrickRatingResult:
    """保守模式：八道关卡筛选 + 评分"""
    result = BrickRatingResult()
    if df is None or df.empty or len(df) < 20:
        result.verdict = "FAIL(数据不足)"
        return result

    close = df["close"].to_numpy(dtype=float)
    result.close_price = float(close[-1])
    result.change_pct = (close[-1] / close[-2] - 1) * 100 if len(close) >= 2 else 0.0

    # 计算指标
    brick, brick_growth_arr, zxdq_s, weekly_bull_s, first_red_idx = _compute_all_indicators(df, config)
    bv = brick.to_numpy(dtype=float)
    result.brick_latest = float(bv[-1])
    result.brick_prev = float(bv[-2]) if len(bv) >= 2 else 0.0
    result.brick_growth = compute_brick_growth(df, brick_col="brick")
    if result.brick_growth is None or not np.isfinite(result.brick_growth):
        result.brick_growth = 0.0
    gr_arr = green_run(bv)
    result.green_run = int(gr_arr[-1])

    # 知行线
    zxdq_val = float(zxdq_s.iloc[-1]) if not zxdq_s.empty and pd.notna(zxdq_s.iloc[-1]) else float("nan")
    zxdkx_val = None  # 需要时再计算

    # 周线
    weekly_bull_val = bool(weekly_bull_s.iloc[-1]) if not weekly_bull_s.empty else False

    pcfg = config["preselect"]
    zcfg = config["zxdq"]
    wcfg = config["weekly"]

    # 执行八道关卡
    check_results = {}
    all_pass = True

    # 关卡1
    ok, reason = _check_daily_return(close, pcfg["daily_return_threshold"])
    check_results["涨幅限制"] = ok

    # 关卡2
    ok, reason = _check_today_red(bv)
    check_results["今日红柱"] = ok

    # 关卡3
    ok, reason = _check_yesterday_green(bv)
    check_results["昨日绿柱"] = ok

    # 关卡4
    ok, reason = _check_rebound_strength(bv, pcfg["brick_growth_ratio"])
    check_results["反弹力度"] = ok

    # 关卡5
    ok, reason = _check_green_run(bv, pcfg["min_prior_green_bars"])
    check_results["连续绿柱"] = ok

    # 关卡6（可选）
    if zcfg.get("zxdq_ratio") is not None:
        ok, reason = _check_zxdq_ratio(float(close[-1]), zxdq_val, zcfg["zxdq_ratio"])
        check_results["ZXDQ约束"] = ok
    else:
        check_results["ZXDQ约束"] = True

    # 关卡7（可选）
    if zcfg.get("require_zxdq_gt_zxdkx", True):
        # 需要 zxdkx 值
        _, zxdkx_s = compute_zx_lines(
            df, m1=zcfg["m1"], m2=zcfg["m2"], m3=zcfg["m3"], m4=zcfg["m4"],
            zxdq_span=zcfg["zxdq_span"],
        )
        zxdkx_val = float(zxdkx_s.iloc[-1]) if not zxdkx_s.empty and pd.notna(zxdkx_s.iloc[-1]) else float("nan")
        ok, reason = _check_zxdq_gt_zxdkx(zxdq_val, zxdkx_val)
        check_results["ZXDQ>ZXDKX"] = ok
    else:
        check_results["ZXDQ>ZXDKX"] = True

    # 关卡8（可选）
    if wcfg.get("require_weekly_ma_bull", True):
        ok, reason = _check_weekly_bull(weekly_bull_val)
        check_results["周线多头"] = ok
    else:
        check_results["周线多头"] = True

    result.check_results = check_results
    result.checks_total = len(check_results)
    result.checks_passed = sum(1 for v in check_results.values() if v)

    # 检查是否全部通过
    failed_checks = [name for name, passed in check_results.items() if not passed]
    all_pass = len(failed_checks) == 0

    if not all_pass:
        # 计算一个信息性的总分（但不 PASS）
        result.first_red_brick_idx = first_red_idx
        result.upper_shadow_ratio = compute_upper_shadow_ratio(df, first_red_idx)
        scores = {
            "brick_growth": _score_brick_growth_val(result.brick_growth),
            "brick_height": _score_brick_height_val(result.brick_latest, bv),
            "green_run": _score_green_run_val(result.green_run),
            "zxdq_position": _score_zxdq_position(float(close[-1]), zxdq_val),
            "weekly_trend": _score_weekly_trend(weekly_bull_val),
            "kline_pattern": _score_kline_pattern(result.upper_shadow_ratio, config)[0],
        }
        result.score_brick_growth = scores["brick_growth"]
        result.score_brick_height = scores["brick_height"]
        result.score_green_run = scores["green_run"]
        result.score_zxdq = scores["zxdq_position"]
        result.score_weekly = scores["weekly_trend"]
        result.score_kline = scores["kline_pattern"]

        w = config["weights"]
        total = sum(scores[k] * w.get(k, 0) for k in scores)
        result.total = max(0.0, min(100.0, round(total, 1)))
        result.grade = _get_grade(result.total)

        fail_reason = failed_checks[0] if failed_checks else "筛选未通过"
        result.verdict = f"FAIL({fail_reason})"
        result.comment = f"未通过关卡: {', '.join(failed_checks)}"
        return result

    # 全部通过 → 用积极模式公式计算评分
    result.first_red_brick_idx = first_red_idx
    result.upper_shadow_ratio = compute_upper_shadow_ratio(df, first_red_idx)
    scores = {
        "brick_growth": _score_brick_growth_val(result.brick_growth),
        "brick_height": _score_brick_height_val(result.brick_latest, bv),
        "green_run": _score_green_run_val(result.green_run),
        "zxdq_position": _score_zxdq_position(float(close[-1]), zxdq_val),
        "weekly_trend": _score_weekly_trend(weekly_bull_val),
        "kline_pattern": _score_kline_pattern(result.upper_shadow_ratio, config)[0],
    }
    result.score_brick_growth = scores["brick_growth"]
    result.score_brick_height = scores["brick_height"]
    result.score_green_run = scores["green_run"]
    result.score_zxdq = scores["zxdq_position"]
    result.score_weekly = scores["weekly_trend"]
    result.score_kline = scores["kline_pattern"]

    _, kline_status = _score_kline_pattern(result.upper_shadow_ratio, config)

    w = config["weights"]
    total = sum(scores[k] * w.get(k, 0) for k in scores)
    result.bonus = _get_bonus(scores)
    total += result.bonus
    result.total = max(0.0, min(100.0, round(total, 1)))

    result.grade = _get_grade(result.total)
    t_cfg = config["thresholds"]
    if kline_status == "fail":
        result.verdict = "FAIL(上影线过长)"
    elif result.total >= t_cfg["pass"]:
        result.verdict = "PASS"
    elif result.total >= t_cfg["watch"]:
        result.verdict = "WATCH"
    else:
        result.verdict = "PASS(低分)"

    parts = [f"全部通关({result.checks_passed}/{result.checks_total})"]
    if result.brick_growth > 0:
        parts.append(f"砖增长:{result.brick_growth:.2f}")
    if kline_status == "fail":
        parts.append(f"上影线过长({result.upper_shadow_ratio:.2f})")
    elif kline_status == "warn":
        parts.append(f"上影线偏长({result.upper_shadow_ratio:.2f})")
    result.comment = "; ".join(parts)

    return result


# =============================================================================
# 入口函数
# =============================================================================


def rate_one(df: pd.DataFrame, config: Optional[dict] = None) -> Optional[BrickRatingResult]:
    """单只股票评分"""
    if config is None:
        config = load_config()
    mode = config.get("mode", "aggressive")
    if mode == "conservative":
        return rate_conservative(df, config)
    return rate_aggressive(df, config)


def rate_batch(data_dir: Path, config: Optional[dict] = None) -> List[BrickRatingResult]:
    """批量评分目录下所有 CSV"""
    if config is None:
        config = load_config()

    csv_files = sorted(data_dir.glob("*.csv"))
    if not csv_files:
        logger.warning("目录 %s 中无 CSV 文件", data_dir)
        return []

    # Pre-fetch industry data
    from pipeline.industry import prefetch_industries
    all_codes = [f.stem for f in csv_files if not f.name.startswith("rating_report")]
    industry_map = prefetch_industries(all_codes)

    results = []
    for fpath in csv_files:
        if fpath.name.startswith("rating_report"):
            continue
        try:
            df = pd.read_csv(fpath, encoding="utf-8")
            if df.empty or len(df) < 15:
                continue
            # 确保列名统一
            for col in ["date", "open", "close", "high", "low", "volume"]:
                if col not in df.columns:
                    continue
            code = fpath.stem
            result = rate_one(df, config)
            if result:
                result.code = code
                ind = industry_map.get(code, {"industry": "未知", "sub_industry": ""})
                result.industry = ind["industry"]
                result.sub_industry = ind["sub_industry"]
                results.append(result)
        except Exception as e:
            logger.warning("处理 %s 失败: %s", fpath.name, e)

    # 排序
    results.sort(key=lambda r: r.total, reverse=True)
    # 排名
    for i, r in enumerate(results):
        if i > 0 and r.total == results[i - 1].total:
            r.rank = results[i - 1].rank
        else:
            r.rank = i + 1

    return results


# =============================================================================
# CLI 入口
# =============================================================================


def main() -> None:
    parser = argparse.ArgumentParser(description="砖型图评分引擎")
    parser.add_argument("path", nargs="?", default=str(_PROJECT_ROOT / "data" / "raw"),
                        help="CSV 文件或目录路径")
    parser.add_argument("--mode", choices=["aggressive", "conservative"], default=None,
                        help="评分模式（覆盖配置）")
    parser.add_argument("-c", "--config", default=str(_CONFIG_PATH),
                        help="配置文件路径")
    args = parser.parse_args()

    config = load_config(Path(args.config))
    if args.mode:
        config["mode"] = args.mode

    data_path = Path(args.path)
    if data_path.is_file():
        # 单文件
        df = pd.read_csv(data_path, encoding="utf-8")
        if df.empty or len(df) < 15:
            print(f"数据不足: {data_path.name}")
            sys.exit(1)
        code = data_path.stem
        result = rate_one(df, config)
        if result:
            result.code = code
            from pipeline.industry import get_industry
            ind = get_industry(code)
            result.industry = ind["industry"]
            result.sub_industry = ind["sub_industry"]
            print(f"结果: {result}")
    else:
        results = rate_batch(data_path, config)
        print(f"\n共评分 {len(results)} 只股票")
        for r in results[:10]:
            print(f"  #{r.rank} {r.code:<8} {r.industry:<10} {r.total:5.1f} {r.grade:<3} {r.verdict:<12} "
                  f"砖增长={r.brick_growth:.2f} 连绿={r.green_run}")


if __name__ == "__main__":
    main()
