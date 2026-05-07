# -*- coding: utf-8 -*-
"""
回测服务层

提供回测运行、查询、管理的后端服务。
"""
from __future__ import annotations

import logging
import sys
from datetime import datetime
from pathlib import Path
from typing import List, Dict, Any, Optional

import yaml

# 添加项目根目录到路径
_PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

from pipeline.backtest.engine import BacktestEngine, BacktestConfig
from pipeline.backtest.strategy import create_strategy
from pipeline.backtest.data_manager import BacktestDataManager
from pipeline.backtest.metrics import calculate_metrics
from pipeline.backtest.backtest_db import (
    init_db, save_backtest, load_backtest, list_backtest_runs, delete_backtest,
)
from pipeline.backtest.report import BacktestReport

logger = logging.getLogger("backtest.service")


def run_backtest_from_config(config: Dict[str, Any]) -> Dict[str, Any]:
    """运行回测

    Args:
        config: 回测配置字典

    Returns:
        包含 run_id, result, metrics 的字典
    """
    # 创建唯一ID
    run_id = datetime.now().strftime("%Y%m%d_%H%M%S")

    # 解析股票池
    stocklist_path = Path(config["universe"].get("stocklist", ""))
    codes = config["universe"].get("codes", [])

    if stocklist_path.exists() and not codes:
        codes = _parse_stocklist(stocklist_path)

    if not codes:
        raise ValueError("股票池为空，请配置 stocklist 或 codes")

    # 创建回测配置
    backtest_cfg = BacktestConfig(
        start_date=config["backtest"]["start_date"],
        end_date=config["backtest"]["end_date"],
        stock_universe=codes,
        initial_capital=config["backtest"]["initial_capital"],
        max_positions=config["portfolio"]["max_positions"],
        position_size_pct=config["portfolio"]["position_size_pct"],
        commission_rate=config["portfolio"]["commission_rate"],
        slippage_pct=config["portfolio"]["slippage_pct"],
        stop_loss_type=config["exit"]["stop_loss"]["type"],
        stop_loss_pct=config["exit"]["stop_loss"]["fixed_pct"],
        take_profit_type=config["exit"]["take_profit"]["type"],
        take_profit_pct=config["exit"]["take_profit"]["fixed_pct"],
        min_hold_days=config["exit"].get("min_hold_days", 1),
        max_hold_days=config["exit"]["max_hold_days"],
    )

    # 创建数据管理器
    cache_dir = _PROJECT_ROOT / "data" / "backtest_cache"
    data_mgr = BacktestDataManager(cache_dir)

    # 加载历史数据
    source = config.get("data_source", {}).get("source", "tencent")
    data_mgr.load_universe(
        codes,
        start=config["backtest"]["start_date"],
        end=config["backtest"]["end_date"],
        source=source,
    )

    # 创建策略
    strategy = create_strategy(config.get("strategy", {}))

    # 运行回测
    engine = BacktestEngine(backtest_cfg, strategy, data_mgr)
    result = engine.run()

    # 计算绩效
    metrics = calculate_metrics(
        result.trades,
        result.daily_values,
        result.config.initial_capital,
    )

    # 保存到数据库
    metrics_dict = {
        "total_return": metrics.total_return,
        "annualized_return": metrics.annualized_return,
        "sharpe_ratio": metrics.sharpe_ratio,
        "max_drawdown": metrics.max_drawdown,
        "max_drawdown_duration": metrics.max_drawdown_duration,
        "win_rate": metrics.win_rate,
        "profit_factor": metrics.profit_factor,
        "avg_win_pct": metrics.avg_win_pct,
        "avg_loss_pct": metrics.avg_loss_pct,
        "avg_hold_days": metrics.avg_hold_days,
        "total_trades": metrics.total_trades,
        "winning_trades": metrics.winning_trades,
        "losing_trades": metrics.losing_trades,
        "best_trade_pct": metrics.best_trade_pct,
        "worst_trade_pct": metrics.worst_trade_pct,
        "calmar_ratio": metrics.calmar_ratio,
    }

    save_backtest(run_id, result, metrics_dict)

    return {
        "run_id": run_id,
        "result": result,
        "metrics": metrics,
        "metrics_dict": metrics_dict,
    }


def get_backtest_runs(limit: int = 50) -> List[Dict[str, Any]]:
    """获取回测记录列表"""
    init_db()
    return list_backtest_runs(limit)


def get_backtest_detail(run_id: str) -> Optional[Dict[str, Any]]:
    """获取回测详情"""
    init_db()
    return load_backtest(run_id)


def remove_backtest(run_id: str) -> bool:
    """删除回测记录"""
    init_db()
    return delete_backtest(run_id)


def load_default_config() -> Dict[str, Any]:
    """加载默认配置"""
    config_path = _PROJECT_ROOT / "config" / "backtest.yaml"
    if not config_path.exists():
        return _get_default_config()

    with open(config_path, "r", encoding="utf-8") as f:
        return yaml.safe_load(f)


def save_config(config: Dict[str, Any]) -> None:
    """保存配置"""
    config_path = _PROJECT_ROOT / "config" / "backtest.yaml"
    with open(config_path, "w", encoding="utf-8") as f:
        yaml.dump(config, f, allow_unicode=True, sort_keys=False)


def _parse_stocklist(path: Path) -> List[str]:
    """解析股票列表文件"""
    if path.suffix == ".txt":
        with open(path, "r", encoding="utf-8") as f:
            return [line.strip() for line in f if line.strip()]
    elif path.suffix in {".csv", ".xls", ".xlsx"}:
        import pandas as pd
        df = pd.read_csv(path) if path.suffix == ".csv" else pd.read_excel(path)
        return df.iloc[:, 0].astype(str).tolist()
    else:
        raise ValueError(f"不支持的股票列表格式: {path.suffix}")


def _get_default_config() -> Dict[str, Any]:
    """获取默认配置"""
    return {
        "backtest": {
            "start_date": "2025-10-01",
            "end_date": "2026-04-30",
            "initial_capital": 100000,
        },
        "universe": {
            "stocklist": "./pipeline/import.txt",
            "codes": [],
        },
        "portfolio": {
            "max_positions": 5,
            "position_size_pct": 0.20,
            "commission_rate": 0.001,
            "slippage_pct": 0.001,
        },
        "exit": {
            "stop_loss": {"type": "signal", "fixed_pct": 0.08},
            "take_profit": {"type": "signal", "fixed_pct": 0.15},
            "min_hold_days": 1,
            "max_hold_days": 30,
        },
        "strategy": {
            "name": "b1_brick_combined",
            "b1_min_total": 75,
            "b1_signal_types": ["B1"],
            "brick_min_total": 75,
            "brick_mode": "aggressive",
            "top_n_brick": 2,
        },
        "data_source": {
            "source": "tencent",
        },
    }
