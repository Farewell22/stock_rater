"""
brick_rater_service.py — 砖型图评分前端服务层

封装 fetch_kline + brick_rater 流程供前端调用。
"""
from __future__ import annotations

import shutil
import tempfile
from dataclasses import asdict
from pathlib import Path
from typing import Any

from pipeline.brick_rater import load_config, rate_one, rate_batch
from pipeline.brick_rater import BrickRatingResult


def fetch_and_rate_brick(
    stocks: list[tuple[str, str]],
    mode: str = "aggressive",
) -> dict[str, Any]:
    """获取K线并执行砖型图评分

    Args:
        stocks: [(code, name), ...]
        mode: aggressive | conservative

    Returns:
        {"results": [...], "kline_data": {code: [{date,open,close,high,low,volume}, ...]}}
    """
    from pipeline.fetch_kline import main as fetch_kline_main

    tmp_dir = tempfile.mkdtemp(prefix="brick_rater_web_")
    tmp_path = Path(tmp_dir)

    try:
        stocklist_file = tmp_path / "_web_stocks.txt"
        with open(stocklist_file, "w", encoding="utf-8") as f:
            for code, name in stocks:
                f.write(f"{code}\t{name or '未知'}\n")

        data_dir = tmp_path / "data"
        data_dir.mkdir()

        fetch_kline_main(
            stocklist_override=str(stocklist_file),
            out_dir_override=str(data_dir),
        )

        config = load_config()
        config["mode"] = mode
        results = rate_batch(data_dir, config)

        # 注入名称
        code_name_map = {code: name for code, name in stocks}
        dicts = []
        for r in results:
            d = asdict(r)
            d["name"] = code_name_map.get(d["code"], "")
            dicts.append(d)

        # 读取K线数据（用于后续保存到数据库）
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


def save_brick_run_to_db(
    results: list[dict[str, Any]],
    run_name: str,
    stock_list: list[tuple[str, str]],
    mode: str = "aggressive",
    kline_data: dict[str, list[dict]] | None = None,
) -> int:
    """将砖型图评分结果保存到 brick_rater.db，返回 run_id"""
    from pipeline.brick_rater_db import BrickRaterDB

    with BrickRaterDB() as db:
        summary = {
            "pass_count": sum(1 for r in results if r.get("verdict") == "PASS"),
            "watch_count": sum(1 for r in results if r.get("verdict") == "WATCH"),
            "fail_count": sum(1 for r in results if r.get("verdict") == "FAIL"),
        }
        run_id = db.create_run(
            name=run_name,
            stock_count=len(results),
            mode=mode,
            summary=summary,
        )
        db.save_imported_stocks(run_id, stock_list)
        db.save_rating_results(run_id, results)
        if kline_data:
            for code, rows in kline_data.items():
                db.save_kline_data(run_id, code, rows)
        return run_id
