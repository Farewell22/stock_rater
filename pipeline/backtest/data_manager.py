# -*- coding: utf-8 -*-
"""
回测数据管理模块

负责下载、缓存、切片历史K线数据，防止未来函数。
"""
from __future__ import annotations

import logging
from pathlib import Path
from typing import Dict, List, Optional

import pandas as pd
import numpy as np

from pipeline.data_source import KLineSource, create_source

logger = logging.getLogger("backtest.data_manager")


class BacktestDataManager:
    """回测数据管理器

    下载并缓存完整的K线历史数据，提供按日期切片的数据访问，
    确保评分时不会使用到"未来"的数据。
    """

    def __init__(self, cache_dir: Path):
        """初始化

        Args:
            cache_dir: 缓存目录路径
        """
        self.cache_dir = cache_dir
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self._data: Dict[str, pd.DataFrame] = {}  # code -> 完整历史数据
        self._source: Optional[KLineSource] = None

    def load_universe(
        self,
        codes: List[str],
        start: str,
        end: str,
        source: str = "tencent",
    ) -> None:
        """加载股票池的历史数据

        Args:
            codes: 股票代码列表
            start: 起始日期 YYYYMMDD
            end: 结束日期 YYYYMMDD
            source: 数据源类型 ("tencent" 或 "tushare")
        """
        self._source = create_source(source)
        logger.info("开始加载 %d 只股票的历史数据 (%s ~ %s)", len(codes), start, end)

        # 为了确保评分有足够的历史数据，实际下载起始日期需要提前
        # B1评分需要至少20天数据，砖型图需要15天，但为了MA20等指标更准确，提前60天
        from datetime import datetime, timedelta
        end_dt = datetime.strptime(start, "%Y-%m-%d")
        # 如果start是 YYYY-MM-DD 格式
        if "-" in start:
            end_dt = datetime.strptime(start, "%Y-%m-%d")
        else:
            end_dt = datetime.strptime(start, "%Y%m%d")

        extended_start = (end_dt - timedelta(days=120)).strftime("%Y%m%d")

        failed_codes = []
        for i, code in enumerate(codes):
            try:
                df = self._load_single(code, extended_start, end)
                if df is not None and not df.empty:
                    self._data[code] = df
                else:
                    failed_codes.append(code)
                if (i + 1) % 50 == 0:
                    logger.info("已加载 %d/%d", i + 1, len(codes))
            except Exception as e:
                logger.warning("加载 %s 失败: %s", code, e)
                failed_codes.append(code)

        logger.info("数据加载完成: 成功 %d，失败 %d", len(self._data), len(failed_codes))
        if failed_codes:
            logger.warning("失败股票: %s", failed_codes[:10])

    def _load_single(
        self,
        code: str,
        start: str,
        end: str,
    ) -> Optional[pd.DataFrame]:
        """加载单只股票数据

        先检查缓存，命中则直接使用；否则从数据源下载。
        """
        # 检查缓存文件
        cache_file = self.cache_dir / f"{code}.parquet"
        if cache_file.exists():
            try:
                df = pd.read_parquet(cache_file)
                # 检查缓存数据是否足够新
                cached_end = df["date"].max()
                requested_end = pd.to_datetime(end)
                if cached_end >= requested_end:
                    return df
            except Exception as e:
                logger.debug("读取缓存失败 %s: %s", code, e)

        # 从数据源下载
        df = self._source.fetch_kline(code, start=start, end=end)
        if df is None or df.empty:
            return None

        # 确保列名正确
        df = df[["date", "open", "close", "high", "low", "volume"]].copy()
        df["date"] = pd.to_datetime(df["date"])

        # 去重、排序
        df = df.drop_duplicates(subset=["date"]).sort_values("date").reset_index(drop=True)

        # 保存缓存
        try:
            df.to_parquet(cache_file, index=False)
        except Exception as e:
            logger.debug("保存缓存失败 %s: %s", code, e)

        return df

    def get_slice(self, code: str, as_of_date: str) -> Optional[pd.DataFrame]:
        """获取截至指定日期的数据切片（防未来函数的核心）

        Args:
            code: 股票代码
            as_of_date: 截止日期 YYYY-MM-DD 或 YYYYMMDD

        Returns:
            只包含 date <= as_of_date 的数据副本
        """
        if code not in self._data:
            return None

        df = self._data[code]

        # 解析日期
        if "-" in as_of_date:
            cutoff = pd.to_datetime(as_of_date)
        else:
            cutoff = pd.to_datetime(as_of_date, format="%Y%m%d")

        # 切片并返回副本
        sliced = df[df["date"] <= cutoff].copy()
        return sliced

    def get_price(self, code: str, date: str) -> Optional[float]:
        """获取指定日期的收盘价

        Args:
            code: 股票代码
            date: 日期 YYYY-MM-DD 或 YYYYMMDD

        Returns:
            收盘价，如果当天无数据返回 None
        """
        df = self._data.get(code)
        if df is None:
            return None

        if "-" in date:
            target = pd.to_datetime(date)
        else:
            target = pd.to_datetime(date, format="%Y%m%d")

        row = df[df["date"] == target]
        if row.empty:
            return None
        return float(row.iloc[0]["close"])

    def get_trading_days(self) -> List[str]:
        """获取所有已加载数据的交易日列表（去重排序）"""
        all_dates = set()
        for df in self._data.values():
            all_dates.update(df["date"].dt.strftime("%Y-%m-%d").tolist())
        return sorted(all_dates)

    def get_trading_days_in_range(self, start: str, end: str) -> List[str]:
        """获取指定范围内的交易日列表"""
        all_days = self.get_trading_days()
        start_dt = pd.to_datetime(start)
        end_dt = pd.to_datetime(end)

        filtered = [
            d for d in all_days
            if start_dt <= pd.to_datetime(d) <= end_dt
        ]
        return filtered

    def get_all_codes(self) -> List[str]:
        """获取所有已加载的股票代码"""
        return list(self._data.keys())

    def has_data(self, code: str) -> bool:
        """检查是否有某股票的数据"""
        return code in self._data and len(self._data[code]) > 0

    def data_length(self, code: str) -> int:
        """获取某股票的数据行数"""
        if code not in self._data:
            return 0
        return len(self._data[code])


# 将 DataFrame 转换为 stock_rater 所需的 KLineRow 列表
def df_to_kline_rows(df: pd.DataFrame) -> List:
    """将 DataFrame 转换为 KLineRow 格式

    KLineRow 是 stock_rater.py 中定义的 dataclass
    """
    from pipeline.stock_rater import KLineRow

    rows = []
    for _, row in df.iterrows():
        rows.append(KLineRow(
            date=row["date"],
            open=float(row["open"]),
            close=float(row["close"]),
            high=float(row["high"]),
            low=float(row["low"]),
            volume=float(row["volume"]),
        ))
    return rows


# 将 DataFrame 转换为 brick_rater 所需格式（已经支持，直接返回）
def df_for_brick_rater(df: pd.DataFrame) -> pd.DataFrame:
    """为砖型图评分准备数据

    brick_rater.rate_one() 已接受 DataFrame，只需确保列名正确
    """
    required_cols = ["date", "open", "close", "high", "low", "volume"]
    df_copy = df[required_cols].copy()
    # 确保数值类型正确
    for col in ["open", "close", "high", "low", "volume"]:
        df_copy[col] = df_copy[col].astype(float)
    return df_copy
