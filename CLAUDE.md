# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project Overview

Stock_rater 是一个基于"Z哥战法"的股票评分系统，提供：
- **批量评分引擎** (`stock_rater.py`): 对股票K线数据进行多维度评分（趋势、位置、量价、N型回调等）
- **砖型图评分** (`brick_rater.py`): 基于砖型图技术的股票筛选
- **持仓助手** (`position_helper.py`): 实时监控持仓股票，提供买卖建议
- **大盘云图** (`market_cloud_fetcher.py`): A股/美股板块涨跌数据抓取与可视化
- **AI行情解读** (`ai_analyst.py`): 基于LLM的市场分析报告生成
- **周线定投** (`weekly_invest.py`): 基于KDJ的定投时机监控

## Environment

- **Python版本**: 使用 `python3` 命令而非 `python`
- **虚拟环境**: `~/python_env/B1_RATE`
- **激活方式**: `source ~/python_env/B1_RATE/bin/activate`

## Common Commands

### 一键流水线（下载→评分→入库）
```bash
# 使用默认配置
./run.sh

# 跳过下载，直接评分
./run.sh --skip-fetch

# 指定运行名称
./run.sh --run-name "早盘扫描"
```

### 数据库查询
```bash
# 列出所有运行记录
./run.sh query

# 查看第1次运行评分结果
./run.sh query 1

# 筛选B1信号
./run.sh query 1 --signal B1
```

### Web管理界面
```bash
# 启动Streamlit前端（端口8502）
./run.sh web
```

### 单独运行各模块
```bash
# K线数据下载
python -m pipeline.fetch_kline

# 批量评分
python -m pipeline.stock_rater              # 默认 data/raw/
python -m pipeline.stock_rater /path/to/csv_dir
python -m pipeline.stock_rater /path/to/000423.csv

# 砖型图评分
python -m pipeline.brick_rater /path/to/csv_dir --mode aggressive

# 监控池管理
python -m pipeline.monitor pool list
python -m pipeline.monitor run
```

## Architecture

### 核心评分引擎 (`stock_rater.py`)

**评分维度（v2.0 - #17算法改进后）**:
| 维度 | 权重 | 说明 |
|------|------|------|
| `n_type_pullback` | 0.30-0.45 | 上涨N型回调到位（核心维度） |
| `chart_perfection` | 0.15-0.25 | 图形完美度 |
| `weekly_trend` | 0.05-0.10 | 周线趋势分类（多头控盘/震荡/逆势） |
| `trend` | 0.05 | 日线趋势 |
| `volume` | 0.05-0.10 | 量价行为 |
| `risk_reward` | 0.10 | 盈亏比 |
| `kdj` | 0.05-0.15 | KDJ评分 |
| `position` | 0.00 | 价格位置（v2.0中权重为0） |
| `abnormal` | 0.05 | 前期异动 |

**B1到位加成机制**:
- N型>=90 且 uptrend → +15 bonus
- N型>=85 且 uptrend 且 有止跌信号 → +15
- N型>=85 且 uptrend → +10
- N型>=75 且 uptrend 且 有止跌信号 → +10

**关键函数**:
- `detect_swing_points()` - 波段高低点检测
- `is_descending_n_type()` - 下跌N型检测（强制FAIL）
- `score_n_type_pullback()` - 上涨N型回调到位评分
- `score_chart_perfection()` - 图形完美度评分
- `detect_ground_volume()` - 地量信号检测
- `detect_bottom_reversal_candle()` - 止跌K线形态检测

### 数据流架构

```
数据源 (tushare/腾讯) → fetch_kline.py → data/raw/*.csv
                                          ↓
                                   stock_rater.py
                                          ↓
    ┌─────────────┬─────────────┼─────────────┬─────────────┐
    ↓             ↓             ↓             ↓             ↓
stock_rater.db  监控池通知   持仓助手     周线定投     AI解读
```

### 配置管理

所有配置文件位于 `config/` 目录：
- `stock_rater.yaml` - 评分引擎配置（权重、阈值、信号参数）
- `fetch_kline.yaml` - 数据下载配置
- `position_helper.yaml` - 持仓助手配置
- `weekly_invest.yaml` - 周线定投配置
- `market_cloud.yaml` - 大盘云图配置
- `ai_analyst.yaml` - AI解读配置

**配置自动备份**: 每次修改配置时，系统会自动备份到 `config/backups/`

### 数据库模块

- `db.py` - 评分系统主数据库（`stock_rater.db`）
- `monitor_db.py` - 监控池数据库
- `position_helper_db.py` - 持仓助手数据库
- `weekly_invest_db.py` - 周线定投数据库
- `market_cloud_db.py` - 大盘云图数据库
- `ai_analyst_db.py` - AI解读报告数据库
- `brick_rater_db.py` - 砖型图评分数据库

### 通知系统 (`pipeline/notify/`)

支持多渠道推送：
- 企业微信 (`wecom.py`)
- 邮件 (`email.py`)
- 微信 (`wechat.py`)

工厂模式: `NotifierFactory.create(config_dict)`

### Web前端 (`web/`)

基于Streamlit的多页面应用：
- `1_📊_评分入口.py` - 评分运行管理
- `2_📡_监控池.py` - 监控池管理
- `3_📅_周线定投.py` - 定投监控
- `4_💼_持仓助手.py` - 持仓管理
- `5_☁️_大盘云图.py` - 市场云图
- `6_⚙️_配置管理.py` - 配置编辑

**认证**: 默认用户名 `admin`，密码存储在 `.streamlit/config.toml`

## Key Algorithms

### Z哥战法B1买入信号

核心逻辑：识别上涨趋势中的N型回调到位买点
1. 检测波段高低点
2. 确认上涨N型结构（非下跌N型）
3. 评分回调到位程度（缩量、止跌信号、支撑位）
4. 计算图形完美度
5. 综合评分 + 加成 → PASS/FAIL判定

### 砖型图评分

基于砖型图（Renko）形态的两种模式：
- **积极模式**: 多维度评分排序
- **保守模式**: 八道关卡筛选

## File Naming Conventions

- CSV数据: `000423.csv` (6位股票代码)
- 配置备份: `{name}_{timestamp}.yaml`
- 日志文件: `{module}.log` → `data/logs/`

## Git Workflow

- 主分支: `master`
- 功能分支: `feature/功能简述`
- 提交格式: `S-A:需求编号-简述` 或 `S-M:需求编号-简述`

## Important Notes

1. **算法演进**: #14复盘发现原算法评分与收益倒挂，#17需求后核心权重转向"上涨N型回调到位"
2. **数据源切换**: 支持Tushare和腾讯财经双数据源，通过配置文件一键切换
3. **定时调度**: 各模块支持独立定时任务配置
4. **pandas 2.x兼容**: 已处理 `fillna(method=)` → `ffill()`/`bfill()` 迁移
