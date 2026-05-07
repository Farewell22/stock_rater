# -*- coding: utf-8 -*-
"""
一键流水线：获取K线数据 → 评分 → 生成报告 → 入库 → 清理

用法:
  python -m pipeline.run_all                        # 使用默认配置
  python -m pipeline.run_all -s ./my_stocks.txt     # 指定股票列表
  python -m pipeline.run_all --skip-fetch            # 跳过下载，直接评分
  python -m pipeline.run_all --run-name "早盘扫描"    # 为本次运行起名
  python -m pipeline.run_all --no-cleanup            # 入库后不清理 data/raw
  python -m pipeline.run_all --no-db                 # 不入库，仅生成文件
"""
from __future__ import annotations

import argparse
import sys
from dataclasses import asdict
from pathlib import Path

if __name__ == "__main__" and __package__ is None:
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from pipeline.fetch_kline import main as fetch_kline
from pipeline.stock_rater import run_rating

_PROJECT_ROOT = Path(__file__).resolve().parent.parent
_DEFAULT_DATA_DIR = _PROJECT_ROOT / "data" / "raw"


def _parse_stock_list(stocklist_path: str) -> list[tuple[str, str]]:
    """解析股票列表文件，返回 [(code, name), ...]。"""
    path = Path(stocklist_path)
    if not path.exists():
        return []
    entries = []
    for line in path.read_text(encoding="utf-8").strip().splitlines():
        parts = line.strip().split(None, 1)
        if len(parts) >= 2:
            entries.append((parts[0], parts[1]))
        elif len(parts) == 1:
            entries.append((parts[0], ""))
    return entries


def main():
    parser = argparse.ArgumentParser(
        description="一键流水线：获取K线数据 → 评分 → 生成报告 → 入库"
    )
    parser.add_argument(
        "-s", "--stocklist",
        default=str(_PROJECT_ROOT / "pipeline" / "import.txt"),
        help="股票列表文件路径（默认: pipeline/import.txt）",
    )
    parser.add_argument(
        "-o", "--output",
        default=str(_DEFAULT_DATA_DIR),
        help="K线数据输出目录（默认: data/raw/）",
    )
    parser.add_argument(
        "--skip-fetch",
        action="store_true",
        help="跳过K线下载，直接对已有数据评分",
    )
    parser.add_argument(
        "--skip-rate",
        action="store_true",
        help="仅下载K线数据，不执行评分",
    )
    parser.add_argument(
        "--run-name", default="",
        help="为本次运行起名（方便后续查找）",
    )
    parser.add_argument(
        "--no-cleanup", action="store_true",
        help="保存到数据库后不清理 data/raw（调试用）",
    )
    parser.add_argument(
        "--no-db", action="store_true",
        help="不保存到数据库，仅生成文件报告",
    )
    args = parser.parse_args()

    data_dir = Path(args.output).resolve()

    # 步骤1：下载K线数据
    if not args.skip_fetch:
        print("=" * 60)
        print("[1/3] 获取K线数据...")
        print("=" * 60)
        fetch_kline(
            stocklist_override=args.stocklist,
            out_dir_override=str(data_dir),
        )
    else:
        print("[跳过] 跳过K线数据下载")

    # 步骤2：评分
    result = None
    if not args.skip_rate:
        print("\n" + "=" * 60)
        print("[2/3] 评分分析...")
        print("=" * 60)
        result = run_rating(data_dir)
        if result is None:
            sys.exit(1)
    else:
        print("[跳过] 跳过评分")

    # 步骤3：保存到数据库 + 清理
    if result is not None and not args.no_db:
        print("\n" + "=" * 60)
        print("[3/3] 保存到数据库...")
        print("=" * 60)
        try:
            from pipeline.db import StockRaterDB

            with StockRaterDB() as db:
                # 创建运行记录
                run_id = db.create_run(
                    name=args.run_name,
                    stock_count=len(result["results"]),
                    config=result["config"],
                    summary=result["summary"],
                )

                # 保存导入的股票列表
                stocks = _parse_stock_list(args.stocklist)
                if stocks:
                    db.save_imported_stocks(run_id, stocks)

                # 批量保存K线数据
                kline_count = db.save_kline_batch(run_id, data_dir)

                # 保存评分结果（注入股票名称）
                stocks_map = {code: name for code, name in stocks}
                result_dicts = []
                for r in result["results"]:
                    d = asdict(r)
                    d["name"] = stocks_map.get(d["code"], "")
                    result_dicts.append(d)
                db.save_rating_results(run_id, result_dicts)

                print(f"  运行记录已保存 (run_id={run_id})")
                print(f"  导入股票: {len(stocks)} 只")
                print(f"  K线数据: {kline_count} 条")
                print(f"  评分结果: {len(result['results'])} 只")

                # 清理 data/raw
                if not args.no_cleanup:
                    deleted = db.cleanup_data_raw(data_dir)
                    print(f"  已清理 {deleted} 个临时文件")
                else:
                    print("  [跳过] 未清理 data/raw (--no-cleanup)")

        except Exception as e:
            print(f"\n[警告] 数据库保存失败: {e}")
            print("  原始数据保留在 data/raw/ 中")

    elif result is not None and args.no_db:
        print("\n[跳过] 跳过数据库保存 (--no-db)")

    print("\n" + "=" * 60)
    print("流水线完成！")
    print("=" * 60)


if __name__ == "__main__":
    main()
