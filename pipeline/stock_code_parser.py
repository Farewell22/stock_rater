# -*- coding: utf-8 -*-
"""
统一股票列表输入解析模块
支持通达信导出的 xls(x) / txt / csv 三种格式，自动检测并返回标准化的 StockEntry 列表。
"""
from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from pathlib import Path

import pandas as pd

logger = logging.getLogger("stock_code_parser")


@dataclass
class StockEntry:
    """标准化股票条目"""
    code: str   # 6 位代码，如 "000423"
    name: str   # 股票名称，如 "东阿阿胶"


def _clean_code(raw: str) -> str:
    """清理股票代码：去除 =\" 等前缀，补齐 6 位"""
    code = re.sub(r'[^0-9]', '', str(raw))
    return code.zfill(6)


def _detect_exchange(code: str) -> str:
    """根据 6 位代码判断交易所：SH / SZ / BJ"""
    if code.startswith(("60", "68", "9")):
        return "SH"
    elif code.startswith(("4", "8")):
        return "BJ"
    else:
        return "SZ"


def _is_valid_code(code: str) -> bool:
    """判断是否为有效的 6 位股票代码"""
    return bool(re.match(r'^\d{6}$', code))


def _parse_xls(file_path: Path) -> list[StockEntry]:
    """
    解析通达信导出的 xls/xlsx 文件。
    通达信导出的 xls 实际是 GBK 编码的 tab 分隔文本。
    """
    entries: list[StockEntry] = []

    # 先判断是否为真正的二进制 Excel 文件
    is_binary_excel = False
    try:
        with open(file_path, 'rb') as f:
            header = f.read(4)
            # OLE2 复合文档头 或 ZIP (xlsx)
            if header in (b'\xd0\xcf\x11\xe0', b'PK\x03\x04'):
                is_binary_excel = True
    except Exception:
        pass

    if is_binary_excel:
        df = pd.read_excel(file_path, dtype=str)
        # 尝试找到代码列和名称列
        code_col = _find_column(df, ['代码', 'code', '股票代码'])
        name_col = _find_column(df, ['名称', 'name', '股票名称'])
    else:
        # 通达信伪 xls：GBK tab 分隔文本
        df = pd.read_csv(file_path, sep='\t', encoding='gbk', dtype=str)
        # 第一列通常是代码，第二列是名称
        code_col = _find_column(df, ['代码', 'code', '股票代码'])
        name_col = _find_column(df, ['名称', 'name', '股票名称'])

    if code_col is None:
        # 回退：使用前两列
        code_col = df.columns[0]
        if len(df.columns) > 1:
            name_col = df.columns[1]
        else:
            name_col = None

    for _, row in df.iterrows():
        raw_code = row.get(code_col, '')
        code = _clean_code(raw_code)
        if not _is_valid_code(code):
            continue
        name = str(row.get(name_col, '')).strip() if name_col else ''
        entries.append(StockEntry(code=code, name=name))

    return entries


def _parse_txt(file_path: Path) -> list[StockEntry]:
    """
    解析 txt 文件，每行格式：000423    东阿阿胶
    """
    entries: list[StockEntry] = []
    pattern = re.compile(r'^(\d{6})\s+(.+)$')

    # 尝试 UTF-8，失败回退 GBK
    for encoding in ('utf-8', 'gbk'):
        try:
            with open(file_path, 'r', encoding=encoding) as f:
                lines = f.readlines()
            break
        except UnicodeDecodeError:
            continue
    else:
        lines = []

    for line in lines:
        line = line.strip()
        if not line:
            continue
        m = pattern.match(line)
        if m:
            entries.append(StockEntry(code=m.group(1), name=m.group(2).strip()))

    return entries


def _parse_csv(file_path: Path) -> list[StockEntry]:
    """
    解析 csv 文件（兼容 StockTradebyZ 原有格式：ts_code, symbol, name, area, industry）
    """
    entries: list[StockEntry] = []
    df = pd.read_csv(file_path, dtype=str)

    # 查找 symbol 列或 ts_code 列
    if 'symbol' in df.columns:
        code_col = 'symbol'
    elif 'ts_code' in df.columns:
        code_col = 'ts_code'
    else:
        # 回退：使用第一列
        code_col = df.columns[0]

    name_col = None
    for candidate in ['name', '名称']:
        if candidate in df.columns:
            name_col = candidate
            break

    for _, row in df.iterrows():
        code = _clean_code(row[code_col])
        if not _is_valid_code(code):
            continue
        name = str(row.get(name_col, '')).strip() if name_col else ''
        entries.append(StockEntry(code=code, name=name))

    return entries


def _find_column(df: pd.DataFrame, candidates: list[str]) -> str | None:
    """在 DataFrame 列名中查找匹配的列"""
    for col in df.columns:
        col_clean = str(col).strip()
        for candidate in candidates:
            if candidate in col_clean:
                return col
    return None


def _filter_by_boards(entries: list[StockEntry], exclude_boards: set[str]) -> list[StockEntry]:
    """基于代码前缀过滤板块"""
    if not exclude_boards:
        return entries

    result = []
    for e in entries:
        if 'gem' in exclude_boards and e.code.startswith(('300', '301')):
            continue
        if 'star' in exclude_boards and e.code.startswith('688'):
            continue
        if 'bj' in exclude_boards and e.code.startswith(('4', '8')):
            continue
        result.append(e)
    return result


def load_stock_list(file_path: str | Path, exclude_boards: set[str] | None = None) -> list[StockEntry]:
    """
    自动检测文件格式并解析股票列表。

    Args:
        file_path: 输入文件路径（.xls/.xlsx/.txt/.csv）
        exclude_boards: 需要排除的板块集合，如 {'gem', 'star', 'bj'}

    Returns:
        标准化的 StockEntry 列表
    """
    file_path = Path(file_path)
    if not file_path.exists():
        raise FileNotFoundError(f"股票列表文件不存在：{file_path}")

    ext = file_path.suffix.lower()

    if ext in ('.xls', '.xlsx'):
        entries = _parse_xls(file_path)
    elif ext == '.txt':
        entries = _parse_txt(file_path)
    elif ext == '.csv':
        entries = _parse_csv(file_path)
    else:
        raise ValueError(f"不支持的文件格式：{ext}，请使用 .xls/.xlsx/.txt/.csv")

    # 去重（保持顺序）
    seen: set[str] = set()
    unique: list[StockEntry] = []
    for e in entries:
        if e.code not in seen:
            seen.add(e.code)
            unique.append(e)
    entries = unique

    # 板块过滤
    if exclude_boards:
        entries = _filter_by_boards(entries, exclude_boards)

    logger.info("从 %s 解析到 %d 只股票（排除板块：%s）",
                file_path.name, len(entries),
                ",".join(sorted(exclude_boards)) if exclude_boards else "无")

    return entries
