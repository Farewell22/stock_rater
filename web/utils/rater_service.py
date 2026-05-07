# -*- coding: utf-8 -*-
"""
评分服务 — 封装 fetch_kline + stock_rater 流程供前端调用
"""
from __future__ import annotations

import shutil
import tempfile
from dataclasses import asdict
from pathlib import Path
from typing import Any

from pipeline.stock_rater import rate_batch


def parse_stock_input(text: str) -> list[tuple[str, str]]:
    """解析用户输入的股票代码，返回 [(code, name), ...]

    支持格式:
      - "000423 东阿阿胶"
      - "000423"  (name 为空)
      - "000423,东阿阿胶"
    每行一个或按回车分隔
    """
    result = []
    for line in text.strip().splitlines():
        line = line.strip()
        if not line:
            continue
        # 支持逗号或空格分隔
        parts = line.replace(",", " ").split(None, 1)
        code = parts[0].strip()
        if len(code) == 6 and code.isdigit():
            name = parts[1].strip() if len(parts) > 1 else ""
            result.append((code, name))
    return result


def fetch_and_rate(stocks: list[tuple[str, str]]) -> dict[str, Any]:
    """获取K线并评分

    Args:
        stocks: [(code, name), ...] 股票列表

    流程:
    1. 创建临时目录
    2. 写入临时股票列表文件（格式: "代码 名称"，与 import.txt 一致）
    3. 调用 fetch_kline.main() 下载数据
    4. 调用 rate_batch() 评分
    5. 转换为字典列表 + 读取K线数据
    6. 清理临时文件

    返回 {"results": [...], "kline_data": {code: [{date,open,close,high,low,volume}, ...]}}
    """
    from pipeline.fetch_kline import main as fetch_kline_main

    tmp_dir = tempfile.mkdtemp(prefix="stock_rater_web_")
    tmp_path = Path(tmp_dir)

    try:
        # 写入临时股票列表（"代码 名称" 格式，兼容 stock_code_parser 的 _parse_txt）
        stocklist_file = tmp_path / "_web_stocks.txt"
        with open(stocklist_file, "w", encoding="utf-8") as f:
            for code, name in stocks:
                f.write(f"{code}\t{name or '未知'}\n")

        # 数据输出目录
        data_dir = tmp_path / "data"
        data_dir.mkdir()

        # 下载K线
        fetch_kline_main(
            stocklist_override=str(stocklist_file),
            out_dir_override=str(data_dir),
        )

        # 评分
        results = rate_batch(data_dir)

        # 转换为字典，保留原始字段名供数据库使用，同时添加 UI 友好字段
        # 构建 code→name 映射，将名称注入结果
        code_name_map = {code: name for code, name in stocks}
        dicts = []
        for r in results:
            d = asdict(r)
            # 注入股票名称（从用户输入中获取）
            d["name"] = code_name_map.get(d["code"], "")
            # 添加 UI 友好的别名（不 pop 原始字段）
            d["total_score"] = d["total"]
            d["stop_price"] = d["stop"]
            d["target_price"] = d["target"]
            dicts.append(d)

        # 在清理前读取K线数据（用于后续保存到数据库）
        kline_data: dict[str, list[dict]] = {}
        import csv as _csv
        for csv_file in sorted(data_dir.glob("*.csv")):
            if csv_file.name.startswith("rating_report"):
                continue
            code = csv_file.stem
            rows = []
            with open(csv_file, "r", encoding="utf-8") as f:
                reader = _csv.DictReader(f)
                for row in reader:
                    rows.append({
                        "date": row["date"],
                        "open": float(row["open"]),
                        "close": float(row["close"]),
                        "high": float(row["high"]),
                        "low": float(row["low"]),
                        "volume": float(row["volume"]),
                    })
            if rows:
                kline_data[code] = rows

        return {"results": dicts, "kline_data": kline_data}

    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)


def save_run_to_db(results: list[dict[str, Any]], run_name: str,
                   stock_list: list[tuple[str, str]],
                   kline_data: dict[str, list[dict]] | None = None) -> int:
    """将评分结果保存到 stock_rater.db，返回 run_id"""
    from pipeline.db import StockRaterDB

    with StockRaterDB() as db:
        summary = {
            "pass_count": sum(1 for r in results if r.get("verdict") == "PASS"),
            "watch_count": sum(1 for r in results if r.get("verdict") == "WATCH"),
            "fail_count": sum(1 for r in results if r.get("verdict") == "FAIL"),
        }
        run_id = db.create_run(
            name=run_name,
            stock_count=len(results),
            config={},
            summary=summary,
        )
        db.save_imported_stocks(run_id, stock_list)
        db.save_rating_results(run_id, results)
        # 保存K线数据
        if kline_data:
            for code, rows in kline_data.items():
                db.save_kline_data(run_id, code, rows)
        return run_id
