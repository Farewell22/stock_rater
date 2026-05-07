# -*- coding: utf-8 -*-
"""
回测报告生成模块

提供多种格式的报告输出。
"""
from __future__ import annotations

import logging
import json
from datetime import datetime
from pathlib import Path
from typing import Optional

from pipeline.backtest.engine import BacktestResult
from pipeline.backtest.metrics import PerformanceMetrics, calculate_metrics

logger = logging.getLogger("backtest.report")


class BacktestReport:
    """回测报告"""

    def __init__(self, result: BacktestResult, metrics: PerformanceMetrics):
        """初始化

        Args:
            result: 回测结果
            metrics: 绩效指标
        """
        self.result = result
        self.metrics = metrics

    def to_text(self) -> str:
        """生成文本报告"""
        lines = [
            "",
            "#" * 60,
            "# 回测报告".center(60),
            "#" * 60,
            "",
            f"回测区间:     {self.result.start_date} ~ {self.result.end_date}",
            f"初始资金:     {self.result.config.initial_capital:,.0f} 元",
            f"最终资金:     {self.result.final_capital:,.0f} 元",
            "",
            str(self.metrics),
            "",
            "=" * 60,
            "交易明细",
            "=" * 60,
        ]

        # 按卖出日期排序
        sorted_trades = sorted(self.result.trades, key=lambda t: (t.sell_date, t.code))

        # 表头
        lines.append(f"{'代码':<8} {'买入日期':<12} {'卖出日期':<12} {'买入价':<8} {'卖出价':<8} "
                     f"{'盈亏%':<8} {'持仓天':<8} {'平仓原因'}")
        lines.append("-" * 90)

        for trade in sorted_trades:
            pnl_sign = "+" if trade.pnl >= 0 else ""
            lines.append(
                f"{trade.code:<8} {trade.buy_date:<12} {trade.sell_date:<12} "
                f"{trade.buy_price:<8.2f} {trade.sell_price:<8.2f} "
                f"{pnl_sign}{trade.pnl_pct:<7.2f}% {trade.hold_days:<8} {trade.sell_reason}"
            )

        lines.append("=" * 60)

        return "\n".join(lines)

    def to_json(self) -> str:
        """生成 JSON 报告"""
        return json.dumps(self.to_dict(), ensure_ascii=False, indent=2)

    def to_dict(self) -> dict:
        """转换为字典"""
        return {
            "config": {
                "start_date": self.result.start_date,
                "end_date": self.result.end_date,
                "initial_capital": self.result.config.initial_capital,
                "max_positions": self.result.config.max_positions,
                "position_size_pct": self.result.config.position_size_pct,
                "commission_rate": self.result.config.commission_rate,
                "slippage_pct": self.result.config.slippage_pct,
            },
            "metrics": {
                "total_return": self.metrics.total_return,
                "annualized_return": self.metrics.annualized_return,
                "sharpe_ratio": self.metrics.sharpe_ratio,
                "max_drawdown": self.metrics.max_drawdown,
                "max_drawdown_duration": self.metrics.max_drawdown_duration,
                "win_rate": self.metrics.win_rate,
                "profit_factor": self.metrics.profit_factor,
                "avg_win_pct": self.metrics.avg_win_pct,
                "avg_loss_pct": self.metrics.avg_loss_pct,
                "avg_hold_days": self.metrics.avg_hold_days,
                "total_trades": self.metrics.total_trades,
                "winning_trades": self.metrics.winning_trades,
                "losing_trades": self.metrics.losing_trades,
                "best_trade_pct": self.metrics.best_trade_pct,
                "worst_trade_pct": self.metrics.worst_trade_pct,
                "calmar_ratio": self.metrics.calmar_ratio,
            },
            "trades": [
                {
                    "code": t.code,
                    "buy_date": t.buy_date,
                    "sell_date": t.sell_date,
                    "buy_price": t.buy_price,
                    "sell_price": t.sell_price,
                    "shares": t.shares,
                    "pnl": t.pnl,
                    "pnl_pct": t.pnl_pct,
                    "hold_days": t.hold_days,
                    "sell_reason": t.sell_reason,
                    "buy_score_data": t.buy_score_data,
                }
                for t in self.result.trades
            ],
            "daily_values": [
                {
                    "date": dv.date,
                    "cash": dv.cash,
                    "positions_value": dv.positions_value,
                    "total_value": dv.total_value,
                }
                for dv in self.result.daily_values
            ],
        }

    def to_csv(self, output_dir: Path) -> list[Path]:
        """导出 CSV 文件

        生成三个文件：
        - backtest_summary.csv - 绩效摘要
        - backtest_trades.csv - 交易明细
        - backtest_daily.csv - 每日净值
        """
        output_dir = Path(output_dir)
        output_dir.mkdir(parents=True, exist_ok=True)

        import pandas as pd

        files = []

        # 1. 绩效摘要
        summary_df = pd.DataFrame([{
            "指标": "总收益率",
            "值": f"{self.metrics.total_return:.2f}%",
        }, {
            "指标": "年化收益率",
            "值": f"{self.metrics.annualized_return:.2f}%",
        }, {
            "指标": "最大回撤",
            "值": f"{self.metrics.max_drawdown:.2f}%",
        }, {
            "指标": "Sharpe比率",
            "值": f"{self.metrics.sharpe_ratio:.2f}",
        }, {
            "指标": "Calmar比率",
            "值": f"{self.metrics.calmar_ratio:.2f}",
        }, {
            "指标": "胜率",
            "值": f"{self.metrics.win_rate:.2f}%",
        }, {
            "指标": "盈亏比",
            "值": f"{self.metrics.profit_factor:.2f}",
        }, {
            "指标": "总交易次数",
            "值": self.metrics.total_trades,
        }, {
            "指标": "盈利交易",
            "值": self.metrics.winning_trades,
        }, {
            "指标": "亏损交易",
            "值": self.metrics.losing_trades,
        }])
        summary_path = output_dir / "backtest_summary.csv"
        summary_df.to_csv(summary_path, index=False, encoding="utf-8-sig")
        files.append(summary_path)

        # 2. 交易明细
        if self.result.trades:
            trades_df = pd.DataFrame([
                {
                    "代码": t.code,
                    "买入日期": t.buy_date,
                    "卖出日期": t.sell_date,
                    "买入价": t.buy_price,
                    "卖出价": t.sell_price,
                    "股数": t.shares,
                    "盈亏金额": t.pnl,
                    "盈亏比例": f"{t.pnl_pct:.2f}%",
                    "持仓天数": t.hold_days,
                    "平仓原因": t.sell_reason,
                    "B1总分": t.buy_score_data.get("b1_total", ""),
                    "砖型图总分": t.buy_score_data.get("brick_total", ""),
                }
                for t in self.result.trades
            ])
            trades_path = output_dir / "backtest_trades.csv"
            trades_df.to_csv(trades_path, index=False, encoding="utf-8-sig")
            files.append(trades_path)

        # 3. 每日净值
        daily_df = pd.DataFrame([
            {
                "日期": dv.date,
                "现金": dv.cash,
                "持仓市值": dv.positions_value,
                "总资产": dv.total_value,
            }
            for dv in self.result.daily_values
        ])
        daily_path = output_dir / "backtest_daily.csv"
        daily_df.to_csv(daily_path, index=False, encoding="utf-8-sig")
        files.append(daily_path)

        return files

    def save(self, output_dir: Path) -> list[Path]:
        """保存报告

        生成文本、JSON、CSV 多种格式
        """
        output_dir = Path(output_dir)
        output_dir.mkdir(parents=True, exist_ok=True)

        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        files = []

        # 文本报告
        text_path = output_dir / f"backtest_report_{timestamp}.txt"
        with open(text_path, "w", encoding="utf-8") as f:
            f.write(self.to_text())
        files.append(text_path)

        # JSON 报告
        json_path = output_dir / f"backtest_report_{timestamp}.json"
        with open(json_path, "w", encoding="utf-8") as f:
            f.write(self.to_json())
        files.append(json_path)

        # CSV 文件
        files.extend(self.to_csv(output_dir))

        logger.info("报告已保存到: %s", output_dir)
        return files


def generate_report(result: BacktestResult) -> str:
    """生成回测报告（便捷函数）

    Args:
        result: 回测结果

    Returns:
        文本格式报告
    """
    metrics = calculate_metrics(
        result.trades,
        result.daily_values,
        result.config.initial_capital,
    )
    report = BacktestReport(result, metrics)
    return report.to_text()


def save_reports(
    result: BacktestResult,
    output_dir: Path,
) -> list[Path]:
    """保存报告到文件（便捷函数）"""
    metrics = calculate_metrics(
        result.trades,
        result.daily_values,
        result.config.initial_capital,
    )
    report = BacktestReport(result, metrics)
    return report.save(output_dir)
