# -*- coding: utf-8 -*-
"""
回测持仓管理模块

提供模拟投资组合、持仓、交易记录的数据结构和操作。
"""
from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import date
from typing import Dict, List, Optional

logger = logging.getLogger("backtest.portfolio")


@dataclass
class Position:
    """单个持仓记录"""
    code: str              # 股票代码
    buy_date: str          # 买入日期 YYYY-MM-DD
    buy_price: float       # 买入价格
    shares: int            # 持股数量
    stop_price: float      # 止损价
    target_price: float    # 目标价（止盈）
    cost_basis: float      # 成本基础（买入价*股数+手续费）

    def current_value(self, current_price: float) -> float:
        """当前市值"""
        return self.shares * current_price

    def unrealized_pnl_pct(self, current_price: float) -> float:
        """浮动盈亏百分比"""
        return (current_price - self.buy_price) / self.buy_price * 100

    def days_held(self, as_of_date: str) -> int:
        """持仓天数"""
        from datetime import datetime
        d1 = datetime.strptime(self.buy_date, "%Y-%m-%d")
        d2 = datetime.strptime(as_of_date, "%Y-%m-%d")
        return (d2 - d1).days


@dataclass
class TradeRecord:
    """完整交易记录（一轮买卖）"""
    code: str              # 股票代码
    buy_date: str          # 买入日期
    buy_price: float       # 买入价格
    sell_date: str         # 卖出日期
    sell_price: float      # 卖出价格
    shares: int            # 成交数量
    pnl: float             # 盈亏金额
    pnl_pct: float         # 盈亏百分比
    hold_days: int         # 持仓天数
    sell_reason: str       # 平仓原因: stop_loss/take_profit/signal_sell/max_hold
    buy_score_data: dict   # 买入时的评分数据（用于分析）

    def __post_init__(self):
        if self.sell_date < self.buy_date:
            raise ValueError(f"卖出日期不能早于买入日期: {self.buy_date} > {self.sell_date}")


@dataclass
class DailyValue:
    """每日组合净值"""
    date: str
    cash: float
    positions_value: float
    total_value: float


@dataclass
class FillOrder:
    """成交订单"""
    code: str
    date: str
    direction: str  # "buy" or "sell"
    price: float
    shares: int
    reason: str


class Portfolio:
    """模拟投资组合

    管理资金、持仓、交易记录，支持开仓、平仓、检查止盈止损。
    """

    def __init__(self, initial_capital: float, max_positions: int):
        self.initial_capital = initial_capital
        self.cash = initial_capital
        self.max_positions = max_positions
        self.positions: Dict[str, Position] = {}  # code -> Position
        self.trade_records: List[TradeRecord] = []
        self.daily_values: List[DailyValue] = []

    @property
    def position_count(self) -> int:
        return len(self.positions)

    def can_open(self) -> bool:
        """是否可以开新仓"""
        return len(self.positions) < self.max_positions

    def available_cash(self) -> float:
        """可用资金"""
        return self.cash

    def open_position(
        self,
        code: str,
        date: str,
        price: float,
        stop_price: float,
        target_price: float,
        commission_rate: float,
        position_size_pct: float,
    ) -> Optional[Position]:
        """开仓

        Args:
            code: 股票代码
            date: 交易日期
            price: 成交价格
            stop_price: 止损价
            target_price: 目标价
            commission_rate: 手续费率
            position_size_pct: 仓位比例（如 0.2 表示20%）

        Returns:
            Position 对象，如果资金不足返回 None
        """
        if not self.can_open():
            logger.warning("已达最大持仓数 %d，无法开仓 %s", self.max_positions, code)
            return None

        # 计算买入金额
        total_value = self.get_total_value(date, None)  # 简化计算，用当前cash+positions
        # 由于当前positions可能没有价格数据，用cash作为近似
        buy_amount = self.cash * position_size_pct

        # 计算股数（100股为一手）
        commission = buy_amount * commission_rate
        buy_shares = int((buy_amount - commission) / price / 100) * 100

        if buy_shares < 100:
            logger.warning("资金不足，无法买入 %s（需 %.2f，可用 %.2f）", code, buy_amount, self.cash)
            return None

        actual_cost = buy_shares * price + commission

        if actual_cost > self.cash:
            logger.warning("资金不足，无法买入 %s（需 %.2f，可用 %.2f）", code, actual_cost, self.cash)
            return None

        # 扣减资金，记录持仓
        self.cash -= actual_cost
        position = Position(
            code=code,
            buy_date=date,
            buy_price=price,
            shares=buy_shares,
            stop_price=stop_price,
            target_price=target_price,
            cost_basis=actual_cost,
        )
        self.positions[code] = position

        logger.info("开仓 %s: %d股 @ %.2f，成本 %.2f，止损 %.2f，目标 %.2f",
                    code, buy_shares, price, actual_cost, stop_price, target_price)
        return position

    def close_position(
        self,
        code: str,
        date: str,
        price: float,
        reason: str,
        commission_rate: float,
    ) -> Optional[TradeRecord]:
        """平仓

        Args:
            code: 股票代码
            date: 交易日期
            price: 成交价格
            reason: 平仓原因
            commission_rate: 手续费率

        Returns:
            TradeRecord 交易记录，如果持仓不存在返回 None
        """
        if code not in self.positions:
            logger.warning("持仓不存在，无法平仓: %s", code)
            return None

        position = self.positions.pop(code)
        proceeds = position.shares * price
        commission = proceeds * commission_rate
        net_proceeds = proceeds - commission

        pnl = net_proceeds - position.cost_basis
        pnl_pct = (price - position.buy_price) / position.buy_price * 100
        hold_days = position.days_held(date)

        self.cash += net_proceeds

        trade = TradeRecord(
            code=code,
            buy_date=position.buy_date,
            buy_price=position.buy_price,
            sell_date=date,
            sell_price=price,
            shares=position.shares,
            pnl=pnl,
            pnl_pct=pnl_pct,
            hold_days=hold_days,
            sell_reason=reason,
            buy_score_data={},  # 稍后由引擎填充
        )
        self.trade_records.append(trade)

        logger.info("平仓 %s: %d股 @ %.2f，盈亏 %.2f (%.2f%%)，原因 %s",
                    code, position.shares, price, pnl, pnl_pct, reason)
        return trade

    def check_stops(
        self,
        date: str,
        get_price_fn,  # (code: str) -> float
        stop_loss_pct: float,
        take_profit_pct: float,
        use_signal_stops: bool,
        min_hold_days: int,
        max_hold_days: int,
        commission_rate: float,
    ) -> List[TradeRecord]:
        """检查所有持仓的止盈止损

        Args:
            date: 当前日期
            get_price_fn: 获取当前价格的函数
            stop_loss_pct: 固定止损比例（当 use_signal_stops=False 时使用）
            take_profit_pct: 固定止盈比例（当 use_signal_stops=False 时使用）
            use_signal_stops: 是否使用信号自带的止损价
            min_hold_days: 最小持仓天数
            max_hold_days: 最大持仓天数
            commission_rate: 手续费率

        Returns:
            触发平仓的交易记录列表
        """
        closed_trades = []
        codes_to_close = []

        for code, pos in self.positions.items():
            current_price = get_price_fn(code)
            if current_price is None:
                continue

            hold_days = pos.days_held(date)
            should_close = False
            reason = ""

            # 检查止损
            if use_signal_stops:
                # 使用信号自带的止损价
                if current_price <= pos.stop_price:
                    should_close = True
                    reason = "stop_loss"
            else:
                # 使用固定比例止损
                loss_pct = (current_price - pos.buy_price) / pos.buy_price
                if loss_pct <= -stop_loss_pct:
                    should_close = True
                    reason = "stop_loss_fixed"

            # 检查止盈（止损未触发时）
            if not should_close:
                if use_signal_stops:
                    if current_price >= pos.target_price:
                        should_close = True
                        reason = "take_profit"
                else:
                    profit_pct = (current_price - pos.buy_price) / pos.buy_price
                    if profit_pct >= take_profit_pct:
                        should_close = True
                        reason = "take_profit_fixed"

            # 检查最大持仓天数
            if not should_close and hold_days >= max_hold_days:
                should_close = True
                reason = "max_hold"

            # 检查最小持仓天数（不到天数不触发止损止盈）
            if should_close and hold_days < min_hold_days and reason in {"stop_loss", "stop_loss_fixed"}:
                logger.debug("%s 持仓仅 %d 天（最小 %d），暂不平仓", code, hold_days, min_hold_days)
                continue

            if should_close:
                codes_to_close.append((code, reason))

        # 执行平仓
        for code, reason in codes_to_close:
            price = get_price_fn(code)
            trade = self.close_position(code, date, price, reason, commission_rate)
            if trade:
                closed_trades.append(trade)

        return closed_trades

    def get_total_value(self, date: str, get_price_fn) -> float:
        """计算总资产（现金+持仓市值）"""
        total = self.cash
        if get_price_fn:
            for code, pos in self.positions.items():
                price = get_price_fn(code)
                if price:
                    total += pos.current_value(price)
        return total

    def record_daily_value(self, date: str, get_price_fn):
        """记录每日净值"""
        positions_value = 0
        if get_price_fn:
            for code, pos in self.positions.items():
                price = get_price_fn(code)
                if price:
                    positions_value += pos.current_value(price)

        self.daily_values.append(DailyValue(
            date=date,
            cash=self.cash,
            positions_value=positions_value,
            total_value=self.cash + positions_value,
        ))
