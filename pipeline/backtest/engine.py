# -*- coding: utf-8 -*-
"""
回测引擎模块

提供 BacktestEngine 和 BacktestConfig 数据类。
"""
from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import List, Optional, Dict, Any, Callable
from datetime import datetime

from pipeline.backtest.data_manager import BacktestDataManager
from pipeline.backtest.strategy import Strategy, Signal
from pipeline.backtest.portfolio import Portfolio, TradeRecord, DailyValue

logger = logging.getLogger("backtest.engine")


@dataclass
class BacktestConfig:
    """回测配置"""
    start_date: str          # 起始日期 YYYY-MM-DD
    end_date: str            # 结束日期 YYYY-MM-DD
    stock_universe: List[str]  # 股票池
    initial_capital: float   # 初始资金
    max_positions: int       # 最大持仓数
    position_size_pct: float # 单次开仓比例（如 0.2 表示20%）
    commission_rate: float   # 手续费率
    slippage_pct: float      # 滑点比例
    stop_loss_type: str      # "signal" 或 "fixed_pct"
    stop_loss_pct: float     # 固定止损比例
    take_profit_type: str    # "signal" 或 "fixed_pct"
    take_profit_pct: float   # 固定止盈比例
    min_hold_days: int       # 最小持仓天数
    max_hold_days: int       # 最大持仓天数


@dataclass
class BacktestResult:
    """回测结果"""
    config: BacktestConfig       # 回测配置
    trades: List[TradeRecord]    # 所有交易记录
    daily_values: List[DailyValue]  # 每日净值
    start_date: str
    end_date: str
    total_trades: int = field(init=False)
    final_capital: float = field(init=False)

    def __post_init__(self):
        self.total_trades = len(self.trades)
        if self.daily_values:
            self.final_capital = self.daily_values[-1].total_value
        else:
            self.final_capital = self.config.initial_capital


class BacktestEngine:
    """回测引擎

    执行历史数据仿真交易的主循环。
    """

    def __init__(
        self,
        config: BacktestConfig,
        strategy: Strategy,
        data_manager: BacktestDataManager,
    ):
        """初始化

        Args:
            config: 回测配置
            strategy: 交易策略
            data_manager: 数据管理器
        """
        self.config = config
        self.strategy = strategy
        self.data_manager = data_manager
        self.portfolio = Portfolio(config.initial_capital, config.max_positions)

        # 用于存储买入时的评分数据
        self._entry_scores: Dict[str, Dict[str, Any]] = {}

    def run(self) -> BacktestResult:
        """运行回测

        Returns:
            BacktestResult 包含所有交易和每日净值
        """
        logger.info("开始回测: %s ~ %s，股票池 %d 只，初始资金 %.0f",
                    self.config.start_date, self.config.end_date,
                    len(self.config.stock_universe), self.config.initial_capital)

        # 获取交易日列表
        trading_days = self.data_manager.get_trading_days_in_range(
            self.config.start_date,
            self.config.end_date,
        )
        logger.info("回测区间共 %d 个交易日", len(trading_days))

        # 主循环
        for i, trade_date in enumerate(trading_days):
            self._run_one_day(trade_date, i == 0)

            if (i + 1) % 20 == 0:
                logger.info("已处理 %d/%d 交易日，当前资金 %.0f",
                            i + 1, len(trading_days), self.portfolio.cash)

        # 记录最后一日净值
        self.portfolio.record_daily_value(
            trading_days[-1],
            lambda c: self.data_manager.get_price(c, trading_days[-1])
        )

        logger.info("回测完成: 共 %d 笔交易，最终资金 %.0f",
                    len(self.portfolio.trade_records),
                    self.portfolio.get_total_value(
                        trading_days[-1],
                        lambda c: self.data_manager.get_price(c, trading_days[-1])
                    ))

        return BacktestResult(
            config=self.config,
            trades=self.portfolio.trade_records,
            daily_values=self.portfolio.daily_values,
            start_date=self.config.start_date,
            end_date=self.config.end_date,
        )

    def _run_one_day(self, date: str, is_first_day: bool) -> None:
        """执行单个交易日的逻辑

        1. 检查持仓止盈止损
        2. 扫描所有股票，生成交易信号
        3. 排序并执行买入信号
        4. 记录当日净值
        """
        # 定义获取当前价格的函数
        def get_price(code: str) -> Optional[float]:
            return self.data_manager.get_price(code, date)

        # 1. 检查止盈止损
        closed_trades = self.portfolio.check_stops(
            date=date,
            get_price_fn=get_price,
            stop_loss_pct=self.config.stop_loss_pct,
            take_profit_pct=self.config.take_profit_pct,
            use_signal_stops=(self.config.stop_loss_type == "signal"),
            min_hold_days=self.config.min_hold_days,
            max_hold_days=self.config.max_hold_days,
            commission_rate=self.config.commission_rate,
        )

        # 清理已平仓股票的评分数据
        for trade in closed_trades:
            self._entry_scores.pop(trade.code, None)

        # 2. 生成买入信号
        buy_signals = []
        for code in self.config.stock_universe:
            # 跳过已持仓的股票
            if code in self.portfolio.positions:
                continue

            # 跳过无数据的股票
            if not self.data_manager.has_data(code):
                continue

            # 生成信号
            try:
                signals = self.strategy.generate_signals(code, date, self.data_manager)
                for sig in signals:
                    if sig.direction == "buy":
                        buy_signals.append(sig)
            except Exception as e:
                logger.warning("生成信号失败 %s @ %s: %s", code, date, e)

        # 3. 排序信号
        buy_signals = self.strategy.rank_signals(buy_signals)

        # 4. 执行买入（受持仓数限制）
        for sig in buy_signals:
            if not self.portfolio.can_open():
                break

            # 计算成交价（加滑点）
            base_price = get_price(sig.code)
            if base_price is None:
                continue

            fill_price = base_price * (1 + self.config.slippage_pct)

            # 使用信号的止损价，或计算固定止损价
            if sig.stop_price > 0:
                stop_price = sig.stop_price
            else:
                stop_price = fill_price * (1 - self.config.stop_loss_pct)

            # 使用信号的目标价，或计算固定止盈价
            if sig.target_price > 0:
                target_price = sig.target_price
            else:
                target_price = fill_price * (1 + self.config.take_profit_pct)

            # 开仓
            position = self.portfolio.open_position(
                code=sig.code,
                date=date,
                price=fill_price,
                stop_price=stop_price,
                target_price=target_price,
                commission_rate=self.config.commission_rate,
                position_size_pct=self.config.position_size_pct,
            )

            if position:
                # 保存评分数据（用于后续分析）
                self._entry_scores[sig.code] = sig.score_data

        # 5. 记录当日净值
        self.portfolio.record_daily_value(date, get_price)

        # 更新交易记录中的评分数据
        for trade in self.portfolio.trade_records:
            if trade.code in self._entry_scores and not trade.buy_score_data:
                trade.buy_score_data = self._entry_scores[trade.code]
