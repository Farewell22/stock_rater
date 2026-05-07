# Stock_rater - 股票K线数据批量获取工具

## 概述

Stock_rater 是一个股票K线数据批量下载工具，支持从通达信导出的股票列表中批量获取日线数据。具备以下特点：

- **多输入格式**：自动识别通达信导出的 xls/xlsx、txt 文本列表、标准 CSV 三种格式
- **多数据源**：支持 Tushare（专业数据）和腾讯财经（免费无需 token）两种数据源，YAML 配置一键切换
- **多线程下载**：线程池并发抓取，带进度条显示
- **限流重试**：自动检测 API 封禁，分级冷却重试机制
- **输出标准化**：每只股票一个 CSV 文件，可直接对接 `/stock-batch-rater` 评分技能

## 工程结构

```
Stock_rater/
├── config/
│   └── fetch_kline.yaml        # 运行配置（数据源、日期、输入文件等）
├── pipeline/
│   ├── stock_code_parser.py    # 输入解析模块（xls/txt/csv 自动检测）
│   ├── data_source.py          # 数据源抽象层（tushare + 腾讯财经）
│   └── fetch_kline.py          # 主下载脚本（多线程、限流重试）
├── data/
│   └── raw/                    # K线数据输出目录（每只股票一个 CSV）
├── needs/                      # 需求文档
└── requirements.txt            # Python 依赖
```

## 快速开始

### 1. 环境准备

```bash
cd /home/wang/workspace/Stock_rater
source ~/python_env/B1_RATE/bin/activate
pip install -r requirements.txt    # 首次运行需安装依赖
```

### 2. 配置

编辑 `config/fetch_kline.yaml`：

```yaml
# 数据源选择
data_source: "tencent"           # "tushare" 或 "tencent"

# 日期范围
start: "20260201"
end: "today"

# 股票列表文件（根据文件扩展名自动识别格式）
stocklist: "/home/wang/temp/example.txt"    # .txt 格式
# stocklist: "/home/wang/temp/临时条件股20260409.xls"  # 通达信导出
# stocklist: "./pipeline/stocklist.csv"      # 标准 CSV

# 排除板块（可选）
exclude_boards: []                # 可选值: gem / star / bj

workers: 8                        # 并发线程数
```

### 3. 运行

```bash
python -m pipeline.fetch_kline
```

输出示例：
```
2026-04-10 [INFO] 腾讯财经数据源已初始化
2026-04-10 [INFO] 从 example.txt 解析到 26 只股票（排除板块：无）
2026-04-10 [INFO] 开始抓取 26 支股票 | 数据源:tencent | 日期:20260401 → 20260410
下载进度: 100%|██████████| 26/26 [00:01<00:00, 36.89it/s]
2026-04-10 [INFO] 全部任务完成，数据已保存至 data/raw
```

## 支持的输入格式

### 通达信导出 xls/xlsx

通达信软件导出的 `.xls` 文件实际是 GBK 编码的 tab 分隔文本，工具自动检测并解析：

```
代码        名称(26)    涨幅%   现价    ...
="000423"   东阿阿胶    1.23    57.19   ...
="000429"   粤高速Ａ    -0.45   12.34   ...
```

### txt 文本列表

每行一个股票，代码和名称用空格分隔：

```
000423    东阿阿胶
000429    粤高速Ａ
600519    贵州茅台
```

### 标准 CSV

兼容 StockTradebyZ 原有格式：

```csv
ts_code,symbol,name,area,industry
000423.SZ,000423,东阿阿胶,山东,中药
600519.SH,600519,贵州茅台,贵州,白酒
```

## 数据源对比

| 特性 | Tushare | 腾讯财经 |
|------|---------|----------|
| 费用 | 需要 token | 免费公开 API |
| 历史深度 | 深厚（多年） | 适中（数月） |
| 数据质量 | 交易所官方数据 | 互联网数据 |
| 实时性 | 日终数据 | 日终数据 |
| 配置 | 需设置 `TUSHARE_TOKEN` 环境变量 | 无需任何配置 |
| 适用场景 | 长周期回测、专业分析 | 短周期选股、日常使用 |

## 输出格式

每只股票生成一个 CSV 文件（如 `data/raw/000423.csv`），格式如下：

```csv
date,open,close,high,low,volume
2026-04-01,57.19,56.34,57.39,56.22,73143.0
2026-04-02,56.58,57.08,57.39,56.18,67362.0
2026-04-03,56.76,56.11,56.96,55.71,47778.0
```

可直接使用 `/stock-batch-rater` 技能进行批量评分：

```
/stock-batch-rater data/raw/
```

## 模块说明

### stock_code_parser.py - 输入解析

统一解析入口 `load_stock_list(file_path, exclude_boards)` 返回 `StockEntry` 列表：

```python
from pipeline.stock_code_parser import load_stock_list

entries = load_stock_list("/home/wang/temp/example.txt")
for e in entries:
    print(e.code, e.name)  # "000423" "东阿阿胶"
```

板块过滤基于代码前缀：
- `gem` — 创业板（300/301 开头）
- `star` — 科创板（688 开头）
- `bj` — 北交所（4/8 开头）

### data_source.py - 数据源抽象

```python
from pipeline.data_source import create_source

source = create_source("tencent")   # 或 "tushare"
source.initialize(config)
df = source.fetch_kline("000423", "20260401", "20260410")
# 返回 DataFrame: date, open, close, high, low, volume
```

### fetch_kline.py - 主脚本

核心流程：加载配置 → 初始化数据源 → 解析股票列表 → 多线程下载 → 数据验证 → 保存 CSV

包含 pandas 2.x 兼容补丁（`fillna(method=)` → `ffill()`/`bfill()`），自动处理 tushare 的 API 兼容问题。

## 注意事项

1. **Tushare 数据源**需要先设置环境变量：`export TUSHARE_TOKEN=你的token`
2. **腾讯数据源**适合短期数据获取（1-3个月），长期历史数据建议使用 Tushare
3. 下载过程中如触发 API 限流，工具会自动冷却 10 分钟后重试，每只股票最多重试 3 次
4. 输出目录中已存在的文件会被覆盖（全量更新模式）
