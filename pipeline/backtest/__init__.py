# -*- coding: utf-8 -*-
"""
回测引擎包

提供策略回测、绩效分析、报告生成等功能。
"""
from __future__ import annotations

from pipeline.backtest.engine import BacktestEngine, BacktestConfig
from pipeline.backtest.strategy import Strategy, Signal
from pipeline.backtest.portfolio import Portfolio, Position, TradeRecord
from pipeline.backtest.data_manager import BacktestDataManager
from pipeline.backtest.metrics import PerformanceMetrics, calculate_metrics
from pipeline.backtest.report import generate_report

__all__ = [
    "BacktestEngine",
    "BacktestConfig",
    "Strategy",
    "Signal",
    "Portfolio",
    "Position",
    "TradeRecord",
    "BacktestDataManager",
    "PerformanceMetrics",
    "calculate_metrics",
    "generate_report",
    "run_backtest",
]


def run_backtest(config_path: str | None = None) -> None:
    """运行回测的便捷入口函数。

    Args:
        config_path: 配置文件路径，默认使用 config/backtest.yaml
    """
    import logging
    from pathlib import Path

    if config_path is None:
        config_path = Path(__file__).parent.parent.parent / "config" / "backtest.yaml"

    logging.basicConfig(level=logging.INFO, format="%(asctime)s - %(levelname)s - %(message)s")

    # 加载配置
    import yaml
    with open(config_path, "r", encoding="utf-8") as f:
        cfg = yaml.safe_load(f)

    # 创建数据管理器
    data_mgr = BacktestDataManager(
        cache_dir=Path(__file__).parent.parent.parent / "data" / "backtest_cache"
    )

    # 创建策略
    from pipeline.backtest.strategy import create_strategy
    strategy = create_strategy(cfg.get("strategy", {}))

    # 创建配置
    backtest_cfg = BacktestConfig(
        start_date=cfg["backtest"]["start_date"],
        end_date=cfg["backtest"]["end_date"],
        stock_universe=[],  # 稍后从 stocklist 加载
        initial_capital=cfg["backtest"]["initial_capital"],
        max_positions=cfg["portfolio"]["max_positions"],
        position_size_pct=cfg["portfolio"]["position_size_pct"],
        commission_rate=cfg["portfolio"]["commission_rate"],
        slippage_pct=cfg["portfolio"]["slippage_pct"],
        stop_loss_type=cfg["exit"]["stop_loss"]["type"],
        stop_loss_pct=cfg["exit"]["stop_loss"]["fixed_pct"],
        take_profit_type=cfg["exit"]["take_profit"]["type"],
        take_profit_pct=cfg["exit"]["take_profit"]["fixed_pct"],
        min_hold_days=cfg["exit"].get("min_hold_days", 1),
        max_hold_days=cfg["exit"]["max_hold_days"],
    )

    # 加载股票池
    stocklist_path = Path(cfg["universe"]["stocklist"])
    if stocklist_path.exists():
        codes = _parse_stocklist(stocklist_path)
        backtest_cfg.stock_universe = codes
    else:
        backtest_cfg.stock_universe = cfg["universe"].get("codes", [])

    # 加载历史数据
    source = cfg["data_source"]["source"]
    data_mgr.load_universe(
        backtest_cfg.stock_universe,
        start=backtest_cfg.start_date,
        end=backtest_cfg.end_date,
        source=source,
    )

    # 运行回测
    engine = BacktestEngine(backtest_cfg, strategy, data_mgr)
    result = engine.run()

    # 生成报告
    report = generate_report(result)
    print(report)


def _parse_stocklist(path: Path) -> list[str]:
    """解析股票列表文件（txt/csv/xls）"""
    if path.suffix == ".txt":
        with open(path, "r", encoding="utf-8") as f:
            return [line.strip() for line in f if line.strip()]
    elif path.suffix in {".csv", ".xls", ".xlsx"}:
        import pandas as pd
        df = pd.read_csv(path) if path.suffix == ".csv" else pd.read_excel(path)
        # 假设第一列是代码
        return df.iloc[:, 0].astype(str).tolist()
    else:
        raise ValueError(f"不支持的股票列表格式: {path.suffix}")
