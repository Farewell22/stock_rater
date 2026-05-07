# -*- coding: utf-8 -*-
"""
回测策略模块

定义策略基类和具体策略实现。
"""
from __future__ import annotations

import logging
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import List, Optional, Dict, Any

from pipeline.backtest.data_manager import BacktestDataManager, df_to_kline_rows, df_for_brick_rater

logger = logging.getLogger("backtest.strategy")


@dataclass
class Signal:
    """交易信号"""
    code: str              # 股票代码
    date: str              # 信号日期
    direction: str         # "buy" or "sell"
    reason: str            # 信号原因描述
    score_data: Dict[str, Any] = field(default_factory=dict)  # 评分数据
    stop_price: float = 0.0
    target_price: float = 0.0


class Strategy(ABC):
    """策略基类

    子类需要实现 generate_signals() 方法定义交易逻辑。
    """

    def __init__(self, config: Dict[str, Any]):
        """初始化

        Args:
            config: 策略配置字典（来自 backtest.yaml 的 strategy 段）
        """
        self.config = config

    @abstractmethod
    def generate_signals(
        self,
        code: str,
        date: str,
        data_manager: BacktestDataManager,
    ) -> List[Signal]:
        """为单只股票生成交易信号

        Args:
            code: 股票代码
            date: 当前日期
            data_manager: 数据管理器

        Returns:
            信号列表，通常为空或包含一个信号
        """
        pass

    def rank_signals(self, signals: List[Signal]) -> List[Signal]:
        """对信号排序（用于选股时排序）

        子类可重写此方法实现自定义排序逻辑。

        Args:
            signals: 待排序的信号列表

        Returns:
            排序后的信号列表（优先级高的在前）
        """
        return signals


class B1BrickCombinedStrategy(Strategy):
    """B1信号 + 砖型图评分前N 策略

    策略逻辑：
    1. 检查 B1 评分是否通过（总分 >= b1_min_total 且信号类型在 b1_signal_types 中）
    2. 检查砖型图评分是否通过（总分 >= brick_min_total）
    3. 对通过筛选的股票，按砖型图评分排序，取前 top_n_brick 只
    4. 只有同时满足以上条件的股票才会产生买入信号
    """

    def __init__(self, config: Dict[str, Any]):
        super().__init__(config)

        # 加载评分配置
        import yaml
        from pathlib import Path

        project_root = Path(__file__).parent.parent.parent
        b1_config_path = project_root / "config" / "stock_rater.yaml"
        brick_config_path = project_root / "config" / "brick_rater.yaml"

        with open(b1_config_path, "r", encoding="utf-8") as f:
            self.b1_config = yaml.safe_load(f)

        with open(brick_config_path, "r", encoding="utf-8") as f:
            self.brick_config = yaml.safe_load(f)

        # 策略参数
        self.b1_min_total = config.get("b1_min_total", 75)
        self.b1_signal_types = set(config.get("b1_signal_types", ["B1"]))
        self.brick_min_total = config.get("brick_min_total", 75)
        self.brick_mode = config.get("brick_mode", "aggressive")
        self.top_n_brick = config.get("top_n_brick", 2)

        # 设置砖型图模式
        self.brick_config["mode"] = self.brick_mode

        logger.info("B1BrickCombinedStrategy 初始化: B1阈值=%d, 砖型图阈值=%d, 取前%d",
                    self.b1_min_total, self.brick_min_total, self.top_n_brick)

    def generate_signals(
        self,
        code: str,
        date: str,
        data_manager: BacktestDataManager,
    ) -> List[Signal]:
        """生成交易信号"""
        # 获取数据切片
        df = data_manager.get_slice(code, date)
        if df is None or len(df) < 20:
            return []

        # B1 评分
        try:
            from pipeline.stock_rater import rate_one_from_rows, load_weights
            rows = df_to_kline_rows(df)
            weights = load_weights()
            b1_result = rate_one_from_rows(rows, code, weights, self.b1_config)
        except Exception as e:
            logger.debug("B1评分失败 %s @ %s: %s", code, date, e)
            return []

        if b1_result is None:
            return []

        # 检查 B1 条件
        b1_pass = (
            b1_result.total >= self.b1_min_total and
            b1_result.signal_type in self.b1_signal_types
        )
        if not b1_pass:
            return []

        # 砖型图评分
        try:
            from pipeline.brick_rater import rate_one as brick_rate_one
            brick_df = df_for_brick_rater(df)
            brick_result = brick_rate_one(brick_df, self.brick_config)
        except Exception as e:
            logger.debug("砖型图评分失败 %s @ %s: %s", code, date, e)
            return []

        if brick_result is None:
            return []

        # 检查砖型图条件
        if brick_result.total < self.brick_min_total:
            return []

        # 两个条件都满足，生成买入信号
        signal = Signal(
            code=code,
            date=date,
            direction="buy",
            reason=f"B1({b1_result.signal_type}, {b1_result.total:.0f}) + 砖型图({brick_result.total:.0f})",
            score_data={
                "b1_total": b1_result.total,
                "b1_signal": b1_result.signal_type,
                "b1_verdict": b1_result.verdict,
                "brick_total": brick_result.total,
                "brick_verdict": brick_result.verdict,
            },
            stop_price=b1_result.stop_price if hasattr(b1_result, "stop_price") else 0,
            target_price=b1_result.target_price if hasattr(b1_result, "target_price") else 0,
        )

        return [signal]

    def rank_signals(self, signals: List[Signal]) -> List[Signal]:
        """按砖型图评分排序"""
        return sorted(
            signals,
            key=lambda s: s.score_data.get("brick_total", 0),
            reverse=True,
        )


class SimpleB1Strategy(Strategy):
    """简单B1策略

    仅使用 B1 评分，不结合砖型图。
    """

    def __init__(self, config: Dict[str, Any]):
        super().__init__(config)

        import yaml
        from pathlib import Path

        project_root = Path(__file__).parent.parent.parent
        b1_config_path = project_root / "config" / "stock_rater.yaml"

        with open(b1_config_path, "r", encoding="utf-8") as f:
            self.b1_config = yaml.safe_load(f)

        self.b1_min_total = config.get("b1_min_total", 75)
        self.b1_signal_types = set(config.get("b1_signal_types", ["B1", "超级B1"]))

    def generate_signals(
        self,
        code: str,
        date: str,
        data_manager: BacktestDataManager,
    ) -> List[Signal]:
        """生成交易信号"""
        df = data_manager.get_slice(code, date)
        if df is None or len(df) < 20:
            return []

        try:
            from pipeline.stock_rater import rate_one_from_rows, load_weights
            rows = df_to_kline_rows(df)
            weights = load_weights()
            b1_result = rate_one_from_rows(rows, code, weights, self.b1_config)
        except Exception as e:
            logger.debug("B1评分失败 %s @ %s: %s", code, date, e)
            return []

        if b1_result is None:
            return []

        if (
            b1_result.total >= self.b1_min_total and
            b1_result.signal_type in self.b1_signal_types
        ):
            return [Signal(
                code=code,
                date=date,
                direction="buy",
                reason=f"B1({b1_result.signal_type}, {b1_result.total:.0f})",
                score_data={
                    "b1_total": b1_result.total,
                    "b1_signal": b1_result.signal_type,
                },
                stop_price=b1_result.stop_price if hasattr(b1_result, "stop_price") else 0,
                target_price=b1_result.target_price if hasattr(b1_result, "target_price") else 0,
            )]

        return []


# 策略工厂函数
def create_strategy(config: Dict[str, Any]) -> Strategy:
    """根据配置创建策略实例

    Args:
        config: 策略配置字典，必须包含 "name" 字段

    Returns:
        策略实例
    """
    name = config.get("name", "b1_brick_combined")

    strategies = {
        "b1_brick_combined": B1BrickCombinedStrategy,
        "simple_b1": SimpleB1Strategy,
    }

    strategy_cls = strategies.get(name)
    if strategy_cls is None:
        raise ValueError(f"未知策略: {name}，可选: {list(strategies.keys())}")

    return strategy_cls(config)
