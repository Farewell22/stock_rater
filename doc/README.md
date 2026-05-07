# Stock_rater 使用手册

> Z哥战法股票批量评分系统 — 从数据获取到评分入库的一站式工具

---

## 快速开始

### 环境准备

```bash
cd ~/workspace/Stock_rater
source ~/python_env/B1_RATE/bin/activate
pip install -r requirements.txt    # 首次运行
```

### 一键运行（推荐）

```bash
./run.sh --run-name "4月12日早盘扫描"
```

执行流程：**下载K线 → 评分分析 → 入库保存 → 清理临时文件**

### 常用命令

```bash
# 跳过下载，直接对已有数据评分入库
./run.sh --skip-fetch --run-name "复盘测试"

# 入库但保留 data/raw 中的文件（调试用）
./run.sh --skip-fetch --no-cleanup

# 不入库，仅生成 CSV/JSON 报告
./run.sh --skip-fetch --no-db

# 指定自定义股票列表
./run.sh -s /path/to/my_stocks.txt

# 仅下载K线数据，不评分
./run.sh --skip-rate
```

---

## 工程结构

```
Stock_rater/
├── run.sh                       # 一键启动脚本
├── config/
│   ├── fetch_kline.yaml         # 数据下载配置（数据源、日期范围）
│   └── stock_rater.yaml         # 评分引擎配置（权重、阈值、信号参数）
├── pipeline/
│   ├── import.txt               # 默认股票列表（代码+名称）
│   ├── stock_code_parser.py     # 股票列表解析器（xls/txt/csv）
│   ├── data_source.py           # 数据源抽象层（tushare/腾讯）
│   ├── fetch_kline.py           # K线数据下载（多线程+限流重试）
│   ├── stock_rater.py           # Z哥战法评分引擎
│   ├── db.py                    # SQLite 数据库模块
│   └── run_all.py               # 流水线编排器
├── data/
│   ├── stock_rater.db           # 评分数据库（自动创建）
│   └── raw/                     # 临时数据目录（入库后自动清理）
├── needs/                       # 需求文档
├── doc/                         # 文档
└── requirements.txt             # Python 依赖
```

---

## 配置说明

### 数据下载 — `config/fetch_kline.yaml`

```yaml
data_source: "tencent"       # 数据源: "tencent"(免费) 或 "tushare"(需token)
start: "20260201"            # 起始日期
end: "today"                 # 结束日期
stocklist: "./pipeline/import.txt"
exclude_boards: []           # 排除板块: gem(创业板) / star(科创板) / bj(北交所)
workers: 8                   # 并发线程数
```

### 评分引擎 — `config/stock_rater.yaml`

```yaml
weights:
  trend: 0.20          # 趋势结构权重
  position: 0.15       # 价格位置权重
  volume: 0.25         # 量价行为权重
  abnormal: 0.20       # 前期异动权重
  risk_reward: 0.20    # 盈亏比权重

thresholds:
  pass: 75             # PASS 判定阈值
  watch: 60            # WATCH 判定阈值

weekly:
  enabled: true        # 启用周线分析
  ma_periods: [5, 10, 20]
```

---

## 评分系统说明

### 五维度评分模型

| 维度 | 权重 | 说明 |
|------|------|------|
| 趋势结构 | 20% | 均线排列（MA5/MA10/MA20）及斜率分析 |
| 价格位置 | 15% | 当前价在近期区间的位置百分比 |
| 量价行为 | 25% | 涨跌量比、缩量放量模式、最大量K线分析 |
| 前期异动 | 20% | 异常放量天数、阶段涨幅、主力建仓迹象 |
| 盈亏比 | 20% | 止损价/目标价计算，风险收益比评估 |

### 信号识别

| 信号 | 类型 | 含义 |
|------|------|------|
| 超级B1 | B1 | 连续缩量4天以上 + J值<-10 + N型结构 |
| B1潜伏 | B1 | 缩量回调至支撑位，主力建仓后的蓄力阶段 |
| 倍量起爆 | B2 | 当日量比≥2，涨幅≥4%，放量突破 |
| 平行重炮 | B2 | 前期放量+缩量回踩+再次放量启动 |
| 跃跃欲试 | B2 | 窄幅整理后放量启动 |
| 灾后重建 | B2 | 急跌后快速反弹 |

### 判定标准

| 判定 | 条件 |
|------|------|
| **PASS** | 总分≥75 且全部硬性指标达标 |
| **WATCH** | 总分60-74，值得关注 |
| **FAIL** | 总分<60 或硬性指标不达标（趋势弱/量价差/无异动） |

### 评级对应

| 评级 | 总分范围 |
|------|----------|
| S | ≥90 |
| A | ≥80 |
| B+ | ≥75 |
| B | ≥70 |
| C | ≥60 |
| D | <60 |

---

## 数据库使用

数据库文件：`data/stock_rater.db`（SQLite，首次运行自动创建）

### 查询历史记录

```python
from pipeline.db import StockRaterDB

with StockRaterDB() as db:
    # 列出所有运行记录
    for r in db.list_runs():
        print(r["id"], r["name"], r["run_date"], r["stock_count"])

    # 获取某次运行的评分结果
    results = db.get_rating_results(run_id=1)

    # 按条件筛选
    b1_picks = db.query_results(run_id=1, signal_type="B1", min_total=60)
```

### 标注成功选股

```python
from pipeline.db import StockRaterDB

with StockRaterDB() as db:
    # 标记成功 + 记录实际收益
    db.annotate_stock(
        run_id=1, code="301587",
        is_successful=True,
        notes="后续涨了15%",
        actual_return=15.0,
    )

    # 查询所有成功选股（跨所有运行，可用于 ML 训练数据）
    picks = db.get_successful_picks()
```

### 数据库表结构

| 表名 | 说明 |
|------|------|
| `runs` | 每次运行记录（日期、名称、配置快照、统计摘要） |
| `imported_stocks` | 每次运行导入的股票列表 |
| `kline_data` | K线数据（按运行隔离） |
| `rating_results` | 评分结果（21个维度字段） |
| `stock_annotations` | 用户标注（成功标记、标签、备注、实际收益） |

---

## 输入格式支持

### txt 文本列表（默认）

```
000423 东阿阿胶
000429 粤高速Ａ
600519 贵州茅台
```

### 通达信导出 xls/xlsx

自动检测 GBK 编码的 tab 分隔文本或二进制 Excel 格式。

### 标准 CSV

```csv
ts_code,symbol,name,area,industry
000423.SZ,000423,东阿阿胶,山东,中药
```

---

## 数据源对比

| 特性 | Tushare | 腾讯财经 |
|------|---------|----------|
| 费用 | 需要 token | 免费公开 API |
| 历史深度 | 多年 | 数月 |
| 配置 | 需设置 `TUSHARE_TOKEN` 环境变量 | 无需配置 |
| 适用场景 | 长周期回测 | 短周期选股、日常使用 |

---

## CLI 参数速查

| 参数 | 说明 | 默认值 |
|------|------|--------|
| `-s, --stocklist` | 股票列表文件路径 | `pipeline/import.txt` |
| `-o, --output` | K线数据输出目录 | `data/raw/` |
| `--skip-fetch` | 跳过K线下载，直接评分 | 关闭 |
| `--skip-rate` | 仅下载，不评分 | 关闭 |
| `--run-name` | 为本次运行起名 | 空 |
| `--no-cleanup` | 入库后不清理 data/raw | 关闭 |
| `--no-db` | 不保存到数据库 | 关闭 |

---

## 注意事项

1. **Tushare 数据源**需先设置：`export TUSHARE_TOKEN=你的token`
2. 触发 API 限流时会自动冷却 10 分钟后重试，每只股票最多重试 3 次
3. 数据库保存失败时，`data/raw/` 中的原始文件会保留，不会丢失数据
4. `data/raw/` 是临时目录，正常入库后会被自动清理
