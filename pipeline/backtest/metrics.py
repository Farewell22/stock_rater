# -*- coding: utf-8 -*-
"""
回测绩效指标计算模块

计算各种风险调整后的收益指标。
"""
from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import List, Optional
from datetime import datetime

import numpy as np

from pipeline.backtest.portfolio import TradeRecord, DailyValue

logger = logging.getLogger("backtest.metrics")


@dataclass
class PerformanceMetrics:
    """绩效指标"""
    total_return: float          # 总收益率 %
    annualized_return: float     # 年化收益率 %
    sharpe_ratio: float          # Sharpe 比率
    max_drawdown: float          # 最大回撤 %
    max_drawdown_duration: int   # 最大回撤持续天数
    win_rate: float              # 胜率 %
    profit_factor: float         # 盈亏比
    avg_win_pct: float           # 平均盈利交易 %
    avg_loss_pct: float          # 平均亏损交易 %
    avg_hold_days: float         # 平均持仓天数
    total_trades: int            # 总交易次数
    winning_trades: int          # 盈利交易数
    losing_trades: int           # 亏损交易数
    best_trade_pct: float        # 最佳交易 %
    worst_trade_pct: float       # 最差交易 %
    calmar_ratio: float          # Calmar 比率（年化收益/最大回撤）
    equity_curve: List[float]    # 每日净值曲线

    def __str__(self) -> str:
        """格式化输出"""
        lines = [
            "=" * 50,
            "回测绩效指标",
            "=" * 50,
            f"总收益率:     {self.total_return:>8.2f}%",
            f"年化收益率:   {self.annualized_return:>8.2f}%",
            f"最大回撤:     {self.max_drawdown:>8.2f}%",
            f"回撤持续:     {self.max_drawdown_duration:>8} 天",
            f"Sharpe 比率:  {self.sharpe_ratio:>8.2f}",
            f"Calmar 比率:  {self.calmar_ratio:>8.2f}",
            "-" * 50,
            f"总交易次数:   {self.total_trades:>8}",
            f"盈利交易:     {self.winning_trades:>8}",
            f"亏损交易:     {self.losing_trades:>8}",
            f"胜率:         {self.win_rate:>8.2f}%",
            f"盈亏比:       {self.profit_factor:>8.2f}",
            f"平均盈利:     {self.avg_win_pct:>8.2f}%",
            f"平均亏损:     {self.avg_loss_pct:>8.2f}%",
            f"最佳交易:     {self.best_trade_pct:>8.2f}%",
            f"最差交易:     {self.worst_trade_pct:>8.2f}%",
            f"平均持仓:     {self.avg_hold_days:>8.1f} 天",
            "=" * 50,
        ]
        return "\n".join(lines)


def calculate_metrics(
    trades: List[TradeRecord],
    daily_values: List[DailyValue],
    initial_capital: float,
) -> PerformanceMetrics:
    """计算绩效指标

    Args:
        trades: 所有交易记录
        daily_values: 每日净值记录
        initial_capital: 初始资金

    Returns:
        PerformanceMetrics 绩效指标
    """
    if not daily_values:
        return _empty_metrics()

    # 提取净值曲线
    equity = [dv.total_value for dv in daily_values]

    # 总收益率
    final_value = equity[-1]
    total_return = (final_value - initial_capital) / initial_capital * 100

    # 年化收益率
    n_days = len(equity)
    annualized_return = (
        (final_value / initial_capital) ** (252 / n_days) - 1
    ) * 100 if n_days > 0 else 0

    # 最大回撤
    max_drawdown, max_dd_duration = _calc_max_drawdown(daily_values)

    # Sharpe 比率（无风险利率设为0）
    sharpe_ratio = _calc_sharpe(equity)

    # Calmar 比率
    calmar_ratio = annualized_return / abs(max_drawdown) if max_drawdown != 0 else 0

    # 交易统计
    if trades:
        winning = [t for t in trades if t.pnl > 0]
        losing = [t for t in trades if t.pnl <= 0]

        total_trades = len(trades)
        winning_trades = len(winning)
        losing_trades = len(losing)

        win_rate = winning_trades / total_trades * 100 if total_trades > 0 else 0

        avg_win_pct = np.mean([t.pnl_pct for t in winning]) if winning else 0
        avg_loss_pct = np.mean([t.pnl_pct for t in losing]) if losing else 0

        profit_factor = (
            abs(sum(t.pnl for t in winning) / sum(t.pnl for t in losing))
            if losing and sum(t.pnl for t in losing) != 0 else 0
        )

        avg_hold_days = np.mean([t.hold_days for t in trades]) if trades else 0

        best_trade_pct = max([t.pnl_pct for t in trades]) if trades else 0
        worst_trade_pct = min([t.pnl_pct for t in trades]) if trades else 0
    else:
        total_trades = 0
        winning_trades = 0
        losing_trades = 0
        win_rate = 0
        avg_win_pct = 0
        avg_loss_pct = 0
        profit_factor = 0
        avg_hold_days = 0
        best_trade_pct = 0
        worst_trade_pct = 0

    return PerformanceMetrics(
        total_return=total_return,
        annualized_return=annualized_return,
        sharpe_ratio=sharpe_ratio,
        max_drawdown=abs(max_drawdown),
        max_drawdown_duration=max_dd_duration,
        win_rate=win_rate,
        profit_factor=profit_factor,
        avg_win_pct=avg_win_pct,
        avg_loss_pct=avg_loss_pct,
        avg_hold_days=avg_hold_days,
        total_trades=total_trades,
        winning_trades=winning_trades,
        losing_trades=losing_trades,
        best_trade_pct=best_trade_pct,
        worst_trade_pct=worst_trade_pct,
        calmar_ratio=calmar_ratio,
        equity_curve=equity,
    )


def _calc_max_drawdown(daily_values: List[DailyValue]) -> tuple[float, int]:
    """计算最大回撤和持续天数

    Returns:
        (最大回撤百分比, 最大回撤持续天数)
    """
    if not daily_values:
        return 0.0, 0

    equity = [dv.total_value for dv in daily_values]
    peak = equity[0]
    max_dd = 0.0
    max_dd_duration = 0

    current_dd_start = 0

    for i, value in enumerate(equity):
        if value > peak:
            peak = value
            current_dd_start = i

        dd = (peak - value) / peak * 100 if peak > 0 else 0
        if dd > max_dd:
            max_dd = dd
            max_dd_duration = i - current_dd_start

    return max_dd, max_dd_duration


def _calc_sharpe(equity: List[float]) -> float:
    """计算 Sharpe 比率（年化）

    假设无风险利率为0，年化交易日为252天
    """
    if len(equity) < 2:
        return 0.0

    # 计算每日收益率
    returns = []
    for i in range(1, len(equity)):
        if equity[i - 1] > 0:
            ret = (equity[i] - equity[i - 1]) / equity[i - 1]
            returns.append(ret)

    if not returns:
        return 0.0

    # 年化 Sharpe = mean(日收益率) / std(日收益率) * sqrt(252)
    mean_ret = np.mean(returns)
    std_ret = np.std(returns)

    if std_ret == 0:
        return 0.0

    sharpe = mean_ret / std_ret * (252 ** 0.5)
    return sharpe


def _empty_metrics() -> PerformanceMetrics:
    """返回空指标"""
    return PerformanceMetrics(
        total_return=0,
        annualized_return=0,
        sharpe_ratio=0,
        max_drawdown=0,
        max_drawdown_duration=0,
        win_rate=0,
        profit_factor=0,
        avg_win_pct=0,
        avg_loss_pct=0,
        avg_hold_days=0,
        total_trades=0,
        winning_trades=0,
        losing_trades=0,
        best_trade_pct=0,
        worst_trade_pct=0,
        calmar_ratio=0,
        equity_curve=[],
    )
