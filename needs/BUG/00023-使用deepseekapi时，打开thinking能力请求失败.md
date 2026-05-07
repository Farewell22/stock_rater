# BUG 报告模板

## 基本信息

| 字段 | 内容 |
|------|------|
| 编号 | BUG-00023 |
| 优先级 | P1(高) |
| 状态 | 已修复 |
| 发现日期 | 2026-05-06 |
| 修复日期 | 2026-05-06 |
| 负责人 | wby |

## 问题描述
- @needs/00035-llm配置中增加deepseek请求支持.md 完成该需求后，项目已经支持使用deepseek了，不过deepseek支持thinking（深度思考模式），项目中也支持了


参考地址：https://api-docs.deepseek.com/zh-cn/guides/thinking_mode
> 思考模式
DeepSeek 模型支持思考模式：在输出最终回答之前，模型会先输出一段思维链内容，以提升最终答案的准确性。

思考模式开关与思考强度控制
控制参数（OpenAI 格式）	控制参数（Anthropic 格式）
思考模式开关(1)	{"thinking": {"type": "enabled/disabled"}}
思考强度控制(2)(3)	{"reasoning_effort": "high/max"}	{"output_config": {"effort": "high/max"}}
(1) 默认思考开关为 enabled
(2) 思考模式下，对普通请求，默认 effort 为 high；对一些复杂 Agent 类请求（如 Claude Code、OpenCode），effort 自动设置为 max
(3) 思考模式下，出于兼容考虑 low、medium 会映射为 high, xhigh 会映射为 max

您在使用 OpenAI SDK 设置 thinking 参数时，需要将 thinking 参数传入 extra_body 中：

response = client.chat.completions.create(
  model="deepseek-v4-pro",
  # ...
  reasoning_effort="high",
  extra_body={"thinking": {"type": "enabled"}}
)
### 环境信息
- 操作系统：
- Python 版本：
- 相关分支/版本：

### 复现步骤
1. 到配置管理-llm配置页面下
2. 正确配置deepseek 相关配置，同时勾选 <启用thinking模式>
3. 执行测试链接
4. 提示：连接测试失败: Completions.create() got an unexpected keyword argument 'thinking'

### 预期行为
1. 应该链接成功

### 实际行为
1. 链接失败

### 错误信息/日志
```
粘贴相关日志或错误堆栈
```

## 附件
- 截图/日志文件路径：
- 相关数据文件：

## 根因分析

根据 DeepSeek 官方文档，thinking 参数需要通过 `extra_body` 传递：

```python
response = client.chat.completions.create(
  model="deepseek-v4-pro",
  reasoning_effort="high",
  extra_body={"thinking": {"type": "enabled"}}
)
```

原代码错误地将 `thinking` 直接作为 `chat.completions.create()` 的参数传递：
```python
kwargs["thinking"] = {"type": "enabled"}  # 错误
response = self.client.chat.completions.create(**kwargs)
```

这导致 OpenAI SDK 抛出异常：`Completions.create() got an unexpected keyword argument 'thinking'`

## 修复方案

修改 `pipeline/llm_client.py` 中的 `DeepSeekProvider` 和 `OpenAIProvider` 类：

**修改前：**
```python
if self.thinking_enabled:
    kwargs["thinking"] = {"type": "enabled"}
response = self.client.chat.completions.create(**kwargs)
```

**修改后：**
```python
extra_body = {}
if self.thinking_enabled:
    extra_body["thinking"] = {"type": "enabled"}
response = self.client.chat.completions.create(**kwargs, extra_body=extra_body)
```

修复涉及的方法：
- `OpenAIProvider.chat()` (第145-149行)
- `DeepSeekProvider.chat()` (第217-222行)

## 验证结果

- [x] 复现步骤已验证
- [x] 修复后功能正常
- [x] 无回归问题

## 关联信息
- 关联需求：
- 关联BUG：
