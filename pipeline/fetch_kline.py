# -*- coding: utf-8 -*-
"""
股票K线数据批量下载脚本
支持多输入格式（xls/txt/csv）和多数据源（tushare/腾讯财经）
"""
from __future__ import annotations

import datetime as dt
import logging
import random
import sys
import time
import warnings
from concurrent.futures import ThreadPoolExecutor, as_completed
from functools import partial
from pathlib import Path
from typing import List, Optional

import os

import pandas as pd
import yaml
from tqdm import tqdm

# 支持两种运行方式：python -m pipeline.fetch_kline 和 python pipeline/fetch_kline.py
if __name__ == "__main__" and __package__ is None:
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from pipeline.stock_code_parser import load_stock_list
from pipeline.data_source import create_source

warnings.filterwarnings("ignore")

# --------------------------- pandas 兼容补丁 --------------------------- #
import pandas as _pd

_orig_fillna = _pd.DataFrame.fillna


def _patched_fillna(self, value=None, *, method=None, axis=None, inplace=False, limit=None, **kwargs):
    if method is not None:
        if method == "ffill":
            return self.ffill(axis=axis, inplace=inplace, limit=limit)
        elif method == "bfill":
            return self.bfill(axis=axis, inplace=inplace, limit=limit)
        else:
            raise ValueError(f"Unsupported fillna method: {method}")
    return _orig_fillna(self, value, axis=axis, inplace=inplace, limit=limit, **kwargs)


_pd.DataFrame.fillna = _patched_fillna  # type: ignore[method-assign]

_orig_series_fillna = _pd.Series.fillna


def _patched_series_fillna(self, value=None, *, method=None, axis=None, inplace=False, limit=None, **kwargs):
    if method is not None:
        if method == "ffill":
            return self.ffill(axis=axis, inplace=inplace, limit=limit)
        elif method == "bfill":
            return self.bfill(axis=axis, inplace=inplace, limit=limit)
        else:
            raise ValueError(f"Unsupported fillna method: {method}")
    return _orig_series_fillna(self, value, axis=axis, inplace=inplace, limit=limit, **kwargs)


_pd.Series.fillna = _patched_series_fillna  # type: ignore[method-assign]

# --------------------------- 全局配置 --------------------------- #

_PROJECT_ROOT = Path(__file__).resolve().parent.parent
_DEFAULT_LOG_DIR = _PROJECT_ROOT / "data" / "logs"

COOLDOWN_SECS = 600
BAN_PATTERNS = (
    "访问频繁", "请稍后", "超过频率", "频繁访问",
    "too many requests", "429",
    "forbidden", "403",
    "max retries exceeded",
)


def _resolve_cfg_path(path_like: str | Path, base_dir: Path = _PROJECT_ROOT) -> Path:
    p = Path(path_like)
    return p if p.is_absolute() else (base_dir / p)


def _default_log_path() -> Path:
    today = dt.date.today().strftime("%Y-%m-%d")
    return _DEFAULT_LOG_DIR / f"fetch_{today}.log"


def setup_logging(log_path: Optional[Path] = None) -> None:
    if log_path is None:
        log_path = _default_log_path()
    log_path = Path(log_path)
    log_path.parent.mkdir(parents=True, exist_ok=True)

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(filename)s:%(lineno)d %(message)s",
        handlers=[
            logging.StreamHandler(sys.stdout),
            logging.FileHandler(log_path, mode="a", encoding="utf-8"),
        ],
    )


logger = logging.getLogger("fetch_kline")


# --------------------------- 限流/封禁处理 --------------------------- #

def _looks_like_ip_ban(exc: Exception) -> bool:
    msg = (str(exc) or "").lower()
    return any(pat in msg for pat in BAN_PATTERNS)


class RateLimitError(RuntimeError):
    pass


def _cool_sleep(base_seconds: int) -> None:
    jitter = random.uniform(0.9, 1.2)
    sleep_s = max(1, int(base_seconds * jitter))
    logger.warning("疑似被限流/封禁，进入冷却期 %d 秒...", sleep_s)
    time.sleep(sleep_s)


# --------------------------- 数据验证 --------------------------- #

def validate(df: pd.DataFrame) -> pd.DataFrame:
    if df is None or df.empty:
        return df

    df = df.drop_duplicates(subset="date").sort_values("date").reset_index(drop=True)

    if df["date"].isna().any():
        raise ValueError("存在缺失日期！")

    if (df["date"] > pd.Timestamp.today()).any():
        raise ValueError("数据包含未来日期，可能抓取错误！")

    return df


# --------------------------- 单只抓取 --------------------------- #

def fetch_one(code: str, start: str, end: str, out_dir: Path, source) -> None:
    csv_path = out_dir / f"{code}.csv"

    for attempt in range(1, 4):
        try:
            new_df = source.fetch_kline(code, start, end)
            if new_df.empty:
                logger.debug("%s 无数据，生成空表。", code)
                new_df = pd.DataFrame(columns=["date", "open", "close", "high", "low", "volume"])
            new_df = validate(new_df)
            new_df.to_csv(csv_path, index=False)
            break
        except Exception as e:
            if _looks_like_ip_ban(e):
                logger.error(f"{code} 第 {attempt} 次抓取疑似被封禁，沉睡 {COOLDOWN_SECS} 秒")
                _cool_sleep(COOLDOWN_SECS)
            else:
                silent_seconds = 30 * attempt
                logger.info(f"{code} 第 {attempt} 次抓取失败，{silent_seconds} 秒后重试：{e}")
                time.sleep(silent_seconds)
    else:
        logger.error("%s 三次抓取均失败，已跳过！", code)


# --------------------------- 配置加载 --------------------------- #

_CONFIG_PATH = Path(__file__).parent.parent / "config" / "fetch_kline.yaml"


def _load_config(config_path: Path = _CONFIG_PATH) -> dict:
    if not config_path.exists():
        raise FileNotFoundError(f"找不到配置文件：{config_path}")
    with open(config_path, "r", encoding="utf-8") as f:
        cfg = yaml.safe_load(f)
    logger.info("已加载配置文件：%s", config_path.resolve())
    return cfg


# --------------------------- 主入口 --------------------------- #

def main(log_path: Optional[Path] = None,
         stocklist_override: Optional[str] = None,
         out_dir_override: Optional[str] = None):
    cfg = _load_config()

    # 日志
    if log_path is None:
        cfg_log = cfg.get("log")
        log_path = _resolve_cfg_path(cfg_log) if cfg_log else _default_log_path()
    setup_logging(log_path)
    logger.info("日志文件：%s", Path(log_path).resolve())

    # 数据源初始化
    source_type = cfg.get("data_source", "tushare")
    source = create_source(source_type)
    source.initialize(cfg)
    logger.info("数据源：%s", source_type)

    # 日期解析
    raw_start = str(cfg.get("start", "20190101"))
    raw_end = str(cfg.get("end", "today"))
    start = dt.date.today().strftime("%Y%m%d") if raw_start.lower() == "today" else raw_start
    end = dt.date.today().strftime("%Y%m%d") if raw_end.lower() == "today" else raw_end

    # 输出目录（支持外部覆盖）
    if out_dir_override:
        out_dir = Path(out_dir_override).resolve()
    else:
        out_dir = _resolve_cfg_path(cfg.get("out", "./data/raw"))
    out_dir.mkdir(parents=True, exist_ok=True)

    # 读取股票列表（支持外部覆盖）
    if stocklist_override:
        stocklist_path = Path(stocklist_override).resolve()
    else:
        stocklist_path = _resolve_cfg_path(cfg.get("stocklist", "./pipeline/stocklist.csv"))
    exclude_boards = set(cfg.get("exclude_boards") or [])
    entries = load_stock_list(stocklist_path, exclude_boards)
    codes = [e.code for e in entries]

    if not codes:
        logger.error("股票列表为空或被过滤后无代码，请检查。")
        sys.exit(1)

    logger.info(
        "开始抓取 %d 支股票 | 数据源:%s | 日期:%s → %s | 排除:%s",
        len(codes), source_type, start, end,
        ",".join(sorted(exclude_boards)) or "无",
    )

    # 多线程抓取
    workers = int(cfg.get("workers", 8))
    fetch_fn = partial(fetch_one, start=start, end=end, out_dir=out_dir, source=source)

    with ThreadPoolExecutor(max_workers=workers) as executor:
        futures = [executor.submit(fetch_fn, code) for code in codes]
        for _ in tqdm(as_completed(futures), total=len(futures), desc="下载进度"):
            pass

    logger.info("全部任务完成，数据已保存至 %s", out_dir.resolve())


if __name__ == "__main__":
    main()
