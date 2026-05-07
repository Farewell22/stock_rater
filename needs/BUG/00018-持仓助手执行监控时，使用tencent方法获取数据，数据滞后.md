# BUG 报告

## 基本信息

| 字段 | 内容 |
|------|------|
| 编号 | BUG-00018 |
| 优先级 | P1(高) |
| 状态 | 已修复 |
| 发现日期 | 2026-04-28 |
| 修复日期 | 2026-04-28 |
| 负责人 | Claude |

## 问题描述

当数据源使用 tencent 时，持仓助手执行监控获取到的数据停留在前一日，而单次评分能获取到正确的最新数据。

### 环境信息
- 操作系统：Linux
- Python 版本：3.12
- 相关分支：feature/rater-eval-1.1

### 复现步骤
1. 在配置管理中，将数据获取设置为 tencent
2. 在持仓助手中执行监控，002648 显示 27.95（昨日收盘价）
3. 在单次评分入口评分，002648 显示 29.00（今日收盘价）

### 预期行为
所有功能模块都应获取到最新的实时价格数据。

### 实际行为
持仓助手获取到的价格滞后一天。

## 根因分析

### API 响应结构

腾讯 `fqkline/get` API 的响应包含两个部分：

```json
{
  "data": {
    "sh600000": {
      "qfqday": [...],  // 前复权历史K线（可能不含当日未完成的bar）
      "day": [...],      // 不复权历史K线
      "qt": {...}        // 实时报价（始终包含最新价格）
    }
  }
}
```

### 问题代码

**位置**：`pipeline/data_source.py` 第 190 行

```python
# 原代码只读取历史K线，完全忽略 qt 实时报价
kline_list = stock_data.get("qfqday") or stock_data.get("day") or []
```

### 根因

1. **历史K线延迟**：腾讯 API 的 `qfqday`/`day` 历史K线在盘中或刚收盘后可能不包含当日bar
2. **未使用实时数据**：响应中的 `qt` 字段始终包含最新价格，但代码完全未使用
3. **影响范围**：所有使用 `TencentSource.fetch_kline()` 的功能
   - 持仓助手监控
   - 周线定投
   - 监控池
   - 单次评分

## 修复方案

### 修改文件

**文件**：`pipeline/data_source.py`

### 修改内容

#### 1. 新增 `_parse_qt_realtime()` 函数（第 23-69 行）

```python
def _parse_qt_realtime(qt_data: dict | list, date_str: str) -> dict | None:
    """从腾讯 API 响应的 qt 字段解析实时报价数据。"""
    try:
        # qt_data 可能是 {market_code: [...]} 格式
        if isinstance(qt_data, dict):
            values = list(qt_data.values())
            if not values:
                return None
            qt_list = values[0]
        elif isinstance(qt_data, list):
            qt_list = qt_data
        else:
            return None

        if not isinstance(qt_list, list) or len(qt_list) < 7:
            return None

        # qt_list 格式: [..., 代码, 名称, 当前价, 昨收, 今开, 成交量, ...]
        current_price = float(qt_list[3]) if qt_list[3] else 0.0
        open_price = float(qt_list[5]) if qt_list[5] else current_price
        volume = float(qt_list[6]) if qt_list[6] else 0.0

        if current_price <= 0:
            return None

        return {
            "date": date_str,
            "open": open_price,
            "close": current_price,
            "high": max(open_price, current_price),
            "low": min(open_price, current_price),
            "volume": volume,
        }
    except (ValueError, TypeError, IndexError) as e:
        logger.debug("解析 qt 实时报价失败: %s", e)
        return None
```

#### 2. 修改 `TencentSource.fetch_kline()` 方法（第 267-292 行）

```python
# 优先使用实时报价更新今日数据（盘中获取最新价）
if not df.empty:
    requested_end = pd.to_datetime(end_fmt)
    last_date = pd.to_datetime(df.iloc[-1]["date"]).normalize()
    requested_end_normalized = requested_end.normalize()

    qt_data = stock_data.get("qt", {})
    if qt_data:
        realtime_row = _parse_qt_realtime(qt_data, end_fmt)
        if realtime_row:
            realtime_date = pd.to_datetime(realtime_row["date"]).normalize()

            # 如果最后一条是请求的结束日期，用实时价格更新（盘中获取最新价）
            if last_date == requested_end_normalized:
                old_close = df.iloc[-1]["close"]
                df.iloc[-1, df.columns.get_loc("close")] = realtime_row["close"]
                # 更新 high/low 以反映最新价格范围
                df.iloc[-1, df.columns.get_loc("high")] = max(
                    df.iloc[-1]["high"], realtime_row["close"]
                )
                df.iloc[-1, df.columns.get_loc("low")] = min(
                    df.iloc[-1]["low"], realtime_row["close"]
                )
                logger.debug("已更新 %s 实时报价: %.2f -> %.2f",
                    code, old_close, realtime_row["close"])
            # 如果最后一条早于请求的结束日期，补充新行
            elif last_date < requested_end_normalized:
                realtime_row["date"] = pd.to_datetime(realtime_row["date"])
                df = pd.concat([df, pd.DataFrame([realtime_row])], ignore_index=True)
                logger.debug("已补充 %s 的实时报价数据: %.2f", code, realtime_row["close"])
```

### 修复逻辑

| 场景 | 处理方式 |
|------|----------|
| 历史K线无今日数据 | 用 `qt` 追加当日新行 |
| 历史K线有今日数据 | 用 `qt` 更新当日 close（盘中获取最新价） |

### 关键改进

1. **盘中实时性**：即使历史K线已包含今日bar，也会用 `qt` 实时价更新 close
2. **全局受益**：修改在数据源底层，所有调用方自动受益
3. **向后兼容**：tushare 数据源不受影响

## 验证结果

### 测试用例

```python
# 测试 002648 数据获取
source = TencentSource()
source.initialize({})
df = source.fetch_kline('002648', '20250601', '20260428')

# 验证结果
assert df.iloc[-1]['date'] == pd.Timestamp('2026-04-28')
assert df.iloc[-1]['close'] == 29.0  # 今日收盘价
```

### 功能验证

| 功能模块 | 测试结果 | 获取价格 |
|----------|----------|----------|
| 持仓助手监控 | ✅ 通过 | 29.00 |
| 周线定投 | ✅ 通过 | 29.00 |
| 监控池 | ✅ 通过 | 29.00 |
| 单次评分 | ✅ 通过 | 29.00 |

### 验证清单

- [x] 复现步骤已验证
- [x] 修复后功能正常
- [x] 无回归问题
- [x] 盘中实时价格获取正常
- [x] 所有受影响模块验证通过

## 关联信息

- 关联需求：持仓助手、周线定投、监控池
- 关联BUG：无
- 修改文件：`pipeline/data_source.py`
