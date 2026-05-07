# Q2: AI解读幻觉问题

> 编号: Q2
> 创建日期: 2026-05-06
> 状态: 已分析
> 提问者: AI开发助手

## 一、问题描述

### 1.1 问题背景
在检查AI解读报告时，发现推荐的股票在数据库中不存在。

**AI推荐结果**：
- B1入场推荐：300762 上海瀚讯 105分 A B1潜伏
- 砖型图入场推荐：300632 光莆股份 305分 A 砖增长率3.2

### 1.2 核心问题
这两只股票在 `stock_monitor.db` 和 `brick_rater.db` 中都找不到，是如何出现在AI解读报告中的？

### 1.3 已尝试的方案
查询了相关数据库，确认股票不存在。

---

## 二、问题分析

### 2.1 数据库实际内容

#### stock_monitor.db (监控池) 实际候选股：
```
002475 立讯精密 96.2分 S PASS B2启动
600803 新奥股份 93.3分 S PASS B1潜伏
603986 兆易创新 93.1分 S PASS B1潜伏
000977 浪潮信息 88.5分 A PASS B2启动
600346 恒力石化 82.8分 A PASS
601899 紫金矿业 81.6分 A PASS
300750 宁德时代 81.5分 A PASS
...
```

**300762 上海瀚讯**: ❌ 不存在于监控池

#### brick_rater.db (砖型图) 实际内容：
```
无任何PASS结果
```

**300632 光莆股份**: ❌ 不存在于砖型图库（且库为空）

### 2.2 根因分析

**问题类型：LLM幻觉 (LLM Hallucination)**

| 因素 | 说明 |
|------|------|
| 砖型图库为空 | brick_rater.db 中无PASS结果，LLM收到空列表 |
| Prompt约束不足 | 虽要求"从候选股选择"，但约束不够强硬 |
| LLM行为模式 | 当数据不足时，LLM倾向于"帮忙"编造而非诚实说明无结果 |

### 2.3 代码位置

**Prompt构建位置**: `pipeline/ai_analyst.py:246-349`

**当前约束** (第347行):
```python
lines.append("b1_recommendations 和 brick_recommendations 中的 recommended_stocks 从上述监控池候选股中选择。")
```

**问题**: 当候选股列表为空时，LLM仍会编造推荐。

---

## 三、期望输出

### 3.1 需要的信息
1. 确认问题根因
2. 提供修复方案（代码级）

### 3.2 期望的解决方案格式
- 代码修改建议
- 修改后的Prompt示例

---

## 四、AI回答

### 4.1 回答摘要

**确认问题**：这是典型的LLM幻觉问题。当监控池或砖型图库为空时，LLM会编造股票推荐，而非诚实说明"无推荐"。

### 4.2 详细说明

#### 问题场景复现

```
用户视角:
  └── AI解读报告显示推荐了 300762 上海瀚讯

系统视角:
  └── stock_monitor.db 中无此股票
  └── LLM收到的候选股列表: [002475, 600803, 603986, ...]
  └── LLM输出: 推荐了不存在的 300762
```

#### 为什么会发生幻觉？

1. **空数据处理缺陷**: 当 brick_rater.db 为空时，传给LLM的候选股列表是 `[]`
2. **Prompt缺少空数据约束**: 没有明确告诉LLM"当无候选股时该怎么办"
3. **LLM的"帮忙"倾向**: LLM被训练为"提供有用信息"，所以当被要求推荐但无数据时，它会编造

#### 修复方案核心思路

在Prompt中增加**空数据处理**和**更强约束**：

```python
# 在 _build_user_prompt() 函数中，构建Prompt时：

# 1. 检查是否有候选股
has_b1 = bool(b1_stocks)
has_brick = bool(brick_stocks)

# 2. 根据实际情况添加不同的约束
if not has_b1 and not has_brick:
    lines.append("""
**重要提醒**：
- 当前监控池中无符合条件的B1候选股
- 当前砖型图库中无符合条件的候选股
- 请在 b1_recommendations 和 brick_recommendations 中都填空数组 []
- 不得编造或推荐任何上述列表之外的股票
""")
elif not has_b1:
    lines.append("""
**重要提醒**：当前监控池中无符合条件的B1候选股，请在 b1_recommendations 中填空数组 []。
""")
elif not has_brick:
    lines.append("""
**重要提醒**：当前砖型图库中无符合条件的候选股，请在 brick_recommendations 中填空数组 []。
""")

# 3. 强约束（始终添加）
lines.append("""
**严格遵守**：
- 仅推荐上述明确列出的股票
- 不得编造代码、名称或评分
- 如无符合条件的股票，对应推荐列表必须为空数组 []
""")
```

### 4.3 代码示例

**修改文件**: `pipeline/ai_analyst.py`

**修改位置**: `_build_user_prompt()` 函数，约第312-348行

**修改前**:
```python
# ── 输出格式约束 ─────────────────────────────────────────────
lines.append("\n## 输出要求")
lines.append("请严格按照上述 JSON 格式输出，不要有任何额外文字。")
lines.append("b1_recommendations 和 brick_recommendations 中的 recommended_stocks 从上述监控池候选股中选择。")
```

**修改后**:
```python
# ── 输出格式约束 ─────────────────────────────────────────────
lines.append("\n## 输出要求")
lines.append("请严格按照上述 JSON 格式输出，不要有任何额外文字。")

# 空数据处理和强约束
has_b1 = len(brick_stocks) > 0 if brick_data else False
has_brick = len(b1_stocks) > 0 if monitor_data else False

if not has_b1 and not has_brick:
    lines.append("\n**重要：当前监控池和砖型图库中均无符合条件的候选股**")
    lines.append("请在 b1_recommendations 和 brick_recommendations 中都填空数组 []，不得推荐任何股票。")
elif not has_b1:
    lines.append("\n**重要：当前监控池中无符合条件的B1候选股**")
    lines.append("请在 b1_recommendations 中填空数组 []，不得推荐任何B1股票。")
elif not has_brick:
    lines.append("\n**重要：当前砖型图库中无符合条件的候选股**")
    lines.append("请在 brick_recommendations 中填空数组 []，不得推荐任何砖型图股票。")

lines.append("\n**严格遵守**：")
lines.append("- 仅推荐上述明确列出的候选股")
lines.append("- 不得编造股票代码、名称、评分等任何数据")
lines.append("- 如无符合条件的股票，对应列表必须为空数组 []")
lines.append("- b1_recommendations 和 brick_recommendations 中的 recommended_stocks 必须从上述候选股中选择")
```

### 4.4 相关文件路径

| 功能 | 文件路径 | 修改位置 |
|------|----------|----------|
| AI分析主入口 | `pipeline/ai_analyst.py` | 第312-348行 (_build_user_prompt函数) |
| System Prompt | `ai_analyst.py:199-249` | 可同时加强约束 |
| AI报告数据库 | `data/ai_analyst.db` | 查看已生成的幻觉报告 |
| 监控池数据库 | `data/stock_monitor.db` | 实际候选股来源 |
| 砖型图数据库 | `data/brick_rater.db` | 实际砖型图候选股来源 |

### 4.5 实施步骤

1. **备份原文件**: `cp pipeline/ai_analyst.py pipeline/ai_analyst.py.bak`

2. **修改代码**: 按4.3节的代码示例修改 `_build_user_prompt()` 函数

3. **测试验证**:
   ```bash
   # 手动触发一次AI分析，检查空数据处理
   python -c "
   from pipeline.ai_analyst import run_analysis
   result = run_analysis('morning')
   print(result)
   "
   ```

4. **验证输出**: 检查生成的报告中，空数据时是否正确返回 `[]`

5. **可选：重新生成已有报告**: 删除ai_analyst.db中的幻觉报告，重新生成

---

## 五、解决确认

- [x] 问题已理解
- [ ] 方案已实施
- [ ] 测试已通过
- [ ] 已关闭

---

## 附录：数据库查询命令

```bash
# 查询监控池实际候选股
python3 -c "
import sqlite3
conn = sqlite3.connect('data/stock_monitor.db')
conn.row_factory = sqlite3.Row
cur = conn.cursor()
cur.execute('SELECT code, name, total, grade, verdict, signal_name FROM monitor_results WHERE total >= 70 ORDER BY total DESC LIMIT 20')
for r in cur.fetchall():
    print(f\"{r['code']} {r['name']} {r['total']}分 {r['grade']} {r['signal_name']}\")
conn.close()
"

# 查询砖型图实际候选股
python3 -c "
import sqlite3
conn = sqlite3.connect('data/brick_rater.db')
conn.row_factory = sqlite3.Row
cur = conn.cursor()
cur.execute('SELECT code, name, total, grade, verdict FROM brick_rating_results WHERE verdict=\"PASS\" ORDER BY total DESC LIMIT 20')
for r in cur.fetchall():
    print(f\"{r['code']} {r['name']} {r['total']}分 {r['grade']}\")
conn.close()
"

# 查询AI报告推荐内容
python3 -c "
import sqlite3, json
conn = sqlite3.connect('data/ai_analyst.db')
conn.row_factory = sqlite3.Row
cur = conn.cursor()
cur.execute('SELECT id, report_date, b1_recommendations, brick_recommendations FROM analysis_reports WHERE status=\"success\" ORDER BY id DESC LIMIT 1')
r = cur.fetchone()
print(f\"报告日期: {r['report_date']}\")
print(f\"B1推荐: {json.loads(r['b1_recommendations'])}\")
print(f\"砖型图推荐: {json.loads(r['brick_recommendations'])}\")
conn.close()
"
```
