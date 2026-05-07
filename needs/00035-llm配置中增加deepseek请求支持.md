# LLM配置中增加DeepSeek请求支持

> 编号: S-00035-A
> 创建日期: 2026-05-06
> 状态: 已批准

## 一、需求概述

### 1.1 背景与动机
<!-- 为什么需要这个功能？解决什么问题？ -->
@needs/00033-AI行情解读功能优化.md

目前已实现LLM大模型接入工程中的数据库，请求得出报告的功能。

1. **DeepSeek量化背景优势**：DeepSeek是量化幻方旗下的大模型，在金融投资分析领域具有天然优势，对股票数据、技术指标理解更深
2. **成本效益**：DeepSeek提供具有竞争力的价格，特别适合高频调用的AI解读场景
3. **支持更多LLM厂商**：降低单一供应商依赖风险，提升系统可用性
4. **技术兼容性**：DeepSeek API完全兼容OpenAI格式，接入成本低

### 1.2 目标
<!-- 这个需求要达成什么目标？ -->
1. LLM配置中增加DeepSeek作为可选提供商
2. 支持DeepSeek最新模型（deepseek-v4-flash、deepseek-v4-pro）
3. 保持与现有Provider架构的兼容性

### 1.3 范围边界
<!-- 包含什么 / 不包含什么 -->

**包含：**
- 增加DeepSeek提供商的选择项
- 新增DeepSeekProvider类实现
- 更新配置文件示例
- 更新工厂方法支持deepseek类型

**不包含：**
- 修改其他版块的功能
- 修改AI解读的业务逻辑
- 修改数据库结构

---

## 二、功能需求

### 2.1 用户故事
作为系统管理员，我希望能够选择DeepSeek作为AI解读的LLM提供商，以便利用量化幻方背景的模型优势，获得更准确的金融投资分析结果。

### 2.2 功能点列表
| 编号 | 功能点 | 优先级 | 说明 |
|------|--------|--------|------|
| F-01 | 新增DeepSeekProvider类 | P0 | 实现DeepSeek API调用逻辑 |
| F-02 | 更新工厂方法 | P0 | 在create_provider中支持deepseek类型 |
| F-03 | 更新配置文件 | P1 | 添加deepseek配置项和注释 |
| F-04 | 环境变量支持 | P1 | 支持DEEPSEEK_API_KEY环境变量 |

### 2.3 详细功能描述

#### F-01: 新增DeepSeekProvider类
**描述：** 实现DeepSeek API的Provider类，处理与DeepSeek API的交互

**输入/前置条件：**
- 已获取DeepSeek API Key（从 [DeepSeek开放平台](https://platform.deepseek.com/) 申请）
- 配置文件中provider设置为"deepseek"

**处理逻辑：**
- DeepSeek API完全兼容OpenAI格式，复用OpenAI SDK
- base_url设置为 `https://api.deepseek.com`
- 支持thinking模式（思考模式）

**输出/后置条件：**
- 返回LLMResponse对象，包含content、tokens、cost等信息

**异常处理：**
- API Key未配置时抛出ValueError
- API调用失败时记录日志并向上抛出异常

---

#### F-02: 更新工厂方法
**描述：** 在create_provider函数中增加deepseek分支

**输入/前置条件：**
- config中provider="deepseek"

**处理逻辑：**
```python
def create_provider(config: dict[str, Any]) -> LLMProvider:
    provider_name = config.get("llm", {}).get("provider", "zhipu")
    llm_config = config.get("llm", {})

    if provider_name == "zhipu":
        return ZhipuProvider(llm_config.get("zhipu", {}))
    elif provider_name == "openai":
        return OpenAIProvider(llm_config.get("openai", {}))
    elif provider_name == "deepseek":  # 新增
        return DeepSeekProvider(llm_config.get("deepseek", {}))
    else:
        raise ValueError(f"不支持的 LLM provider: {provider_name}")
```

**输出/后置条件：**
- 返回DeepSeekProvider实例

**异常处理：**
- provider不支持的抛出ValueError

---

#### F-03: 更新配置文件
**描述：** 在ai_analyst.yaml中添加deepseek配置项

**输入/前置条件：**
- 配置文件存在

**处理逻辑：**
```yaml
llm:
  provider: deepseek  # 新增选项
  deepseek:
    api_key: ${DEEPSEEK_API_KEY}
    model: deepseek-v4-flash  # 或 deepseek-v4-pro
    max_tokens: 4096
    temperature: 0.3
    thinking:
      type: enabled  # 启用思考模式
      reasoning_effort: high  # 推理强度: low/medium/high
```

**输出/后置条件：**
- 配置文件包含deepseek配置项
- 配置备份自动创建

**异常处理：**
- 配置加载失败时返回空配置

---

#### F-04: 环境变量支持
**描述：** 支持通过环境变量配置API Key

**输入/前置条件：**
- 系统环境变量中设置DEEPSEEK_API_KEY

**处理逻辑：**
- 复用现有的_resolve_env_var函数
- 支持格式：`${DEEPSEEK_API_KEY}` 或 `${DEEPSEEK_API_KEY:-default_value}`

**输出/后置条件：**
- 优先使用环境变量，配置文件中可为空或占位符

**异常处理：**
- 环境变量未设置且配置文件中未提供时抛出ValueError

---

## 三、技术方案

### 3.1 实现思路
<!-- 核心技术方案概述 -->

**设计原则**：最小化修改，最大化复用

1. **复用OpenAI SDK**：DeepSeek API完全兼容OpenAI格式，直接使用OpenAI的Python SDK
2. **继承现有架构**：遵循LLMProvider抽象基类设计
3. **配置驱动**：通过配置文件切换Provider，无需代码改动

### 3.2 流程图/时序图
```
用户配置 deepseek
         ↓
   加载 ai_analyst.yaml
         ↓
   create_provider("deepseek")
         ↓
   DeepSeekProvider.__init__()
   ├─ 读取 api_key (环境变量优先)
   ├─ 设置 base_url = "https://api.deepseek.com"
   └─ 创建 OpenAI client
         ↓
   调用 AI 解析
   ├─ 组装 Prompt
   ├─ provider.chat()
   │  └─ POST /chat/completions
   │     ├─ model: deepseek-v4-flash
   │     ├─ messages: [...]
   │     └─ thinking: {type: "enabled"}
   └─ 解析响应
```

### 3.3 文件变更清单

#### 新建文件
| 文件路径 | 说明 |
|----------|------|
| (无) | 复用现有文件结构 |

#### 修改文件
| 文件路径 | 变更说明 |
|----------|----------|
| `pipeline/ai_analyst.py` | 新增DeepSeekProvider类，更新create_provider工厂方法 |
| `config/ai_analyst.yaml` | 添加deepseek配置项示例 |

### 3.4 关键代码设计

#### DeepSeekProvider类实现

```python
class DeepSeekProvider(LLMProvider):
    """DeepSeek Provider

    DeepSeek API 完全兼容 OpenAI 格式，复用 OpenAI SDK。
    API 文档: https://api-docs.deepseek.com/zh-cn/
    """

    def __init__(self, config: dict[str, Any]):
        super().__init__(config)
        api_key = _resolve_env_var(config.get("api_key", ""))
        if not api_key:
            raise ValueError(
                "DeepSeek API key 未配置，请设置环境变量 DEEPSEEK_API_KEY "
                "或在配置文件中提供"
            )
        from openai import OpenAI

        # DeepSeek 使用 OpenAI 兼容的 API
        self.client = OpenAI(
            api_key=api_key,
            base_url="https://api.deepseek.com",  # 关键：使用 DeepSeek 的 base_url
        )
        # 支持思考模式配置
        self.thinking = config.get("thinking", {"type": "disabled"})
        logger.info(
            f"DeepSeekProvider 初始化完成: model={self.model}, "
            f"thinking={self.thinking.get('type', 'disabled')}"
        )

    def chat(self, system_prompt: str, user_prompt: str) -> LLMResponse:
        messages = [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ]

        # 构建请求参数
        request_params = {
            "model": self.model,
            "messages": messages,
            "temperature": self.temperature,
            "max_tokens": self.max_tokens,
        }

        # 如果启用思考模式，添加 thinking 参数
        if self.thinking.get("type") == "enabled":
            request_params["thinking"] = {
                "type": "enabled",
                "reasoning_effort": self.thinking.get("reasoning_effort", "medium"),
            }

        try:
            response = self.client.chat.completions.create(**request_params)
            content = response.choices[0].message.content

            usage = response.usage
            prompt_tokens = usage.prompt_tokens if usage else 0
            completion_tokens = usage.completion_tokens if usage else 0
            total_tokens = usage.total_tokens if usage else 0

            # 成本估算（DeepSeek V4 Flash 约 ¥0.14/1M tokens）
            # 详见: https://api-docs.deepseek.com/zh-cn/pricing
            cost_usd = (prompt_tokens + completion_tokens) / 1_000_000 * 0.02

            return LLMResponse(
                content=content,
                prompt_tokens=prompt_tokens,
                completion_tokens=completion_tokens,
                total_tokens=total_tokens,
                total_cost_usd=cost_usd,
            )
        except Exception as e:
            logger.error(f"DeepSeek API 调用失败: {e}")
            raise
```

#### 工厂方法更新

```python
def create_provider(config: dict[str, Any]) -> LLMProvider:
    """根据配置创建 LLM Provider

    支持的 Provider:
      - zhipu: 智谱AI GLM
      - openai: OpenAI / Azure / 兼容接口
      - deepseek: DeepSeek (量化幻方)
    """
    provider_name = config.get("llm", {}).get("provider", "zhipu")
    llm_config = config.get("llm", {})

    if provider_name == "zhipu":
        return ZhipuProvider(llm_config.get("zhipu", {}))
    elif provider_name == "openai":
        return OpenAIProvider(llm_config.get("openai", {}))
    elif provider_name == "deepseek":  # 新增
        return DeepSeekProvider(llm_config.get("deepseek", {}))
    else:
        raise ValueError(
            f"不支持的 LLM provider: {provider_name}，"
            f"支持的选项: zhipu, openai, deepseek"
        )
```

### 3.5 数据/配置变更

#### 配置文件修改：`config/ai_analyst.yaml`

```yaml
# LLM 提供商配置
llm:
  # 可选值: zhipu, openai, deepseek
  provider: deepseek

  # DeepSeek 配置（量化幻方）
  deepseek:
    # API Key: 从 https://platform.deepseek.com/ 获取
    # 支持环境变量: ${DEEPSEEK_API_KEY}
    api_key: ${DEEPSEEK_API_KEY}

    # 模型选择
    # - deepseek-v4-flash: 高性价比，适合高频调用
    # - deepseek-v4-pro: 更强推理能力
    # - deepseek-chat: 旧模型（将于2026/07/24弃用）
    model: deepseek-v4-flash

    # 生成参数
    max_tokens: 4096
    temperature: 0.3

    # 思考模式（DeepSeek 特有）
    thinking:
      type: enabled  # enabled / disabled
      reasoning_effort: high  # low / medium / high

# 其他配置保持不变...
schedule:
  morning_analysis:
    enabled: true
    hour: 8
    minute: 45
    day_of_week: mon-fri
  evening_analysis:
    enabled: true
    hour: 17
    minute: 0
    day_of_week: mon-fri

analysis:
  top_sectors_count: 10
  top_stocks_count: 20
  week_comparison: true
  batch_b1_min_score: 85
  monitor_min_score: 70
  brick_min_score: 70
  cloud_history_days: 7

retention:
  days: 180
```

#### 环境变量配置

```bash
# 添加到 ~/.bashrc 或 ~/.zshrc
export DEEPSEEK_API_KEY="your-api-key-here"
```

---

## 四、非功能需求

### 4.1 性能要求
- API调用响应时间不超过30秒（与现有Provider一致）
- 支持流式输出（可选，暂不实现）
- Token统计和成本计算准确

### 4.2 安全性要求
- API Key通过环境变量配置，不硬编码在代码中
- 支持配置文件中的敏感信息使用环境变量占位符
- API通信使用HTTPS加密

### 4.3 兼容性要求
- 保持与现有ZhipuProvider、OpenAIProvider的接口一致性
- 配置文件向后兼容（不支持deepseek时系统仍正常运行）
- Python版本：3.10+
- 依赖：openai库（已存在）


---

## 五、测试与验收

### 5.1 测试用例
| 编号 | 场景 | 前置条件 | 操作步骤 | 预期结果 |
|------|------|----------|----------|----------|
| T-01 | DeepSeek初始化成功 | 环境变量DEEPSEEK_API_KEY已设置 | 创建DeepSeekProvider实例 | 初始化成功，日志记录模型和thinking配置 |
| T-02 | DeepSeek初始化失败 | 环境变量和配置文件均无API Key | 创建DeepSeekProvider实例 | 抛出ValueError异常 |
| T-03 | 基础对话功能 | DeepSeekProvider已初始化 | 调用chat方法 | 返回LLMResponse，content非空 |
| T-04 | 思考模式启用 | 配置thinking.type=enabled | 调用chat方法 | 请求包含thinking参数 |
| T-05 | 工厂方法支持deepseek | 配置provider=deepseek | 调用create_provider | 返回DeepSeekProvider实例 |
| T-06 | AI解读完整流程 | 配置使用deepseek | 运行run_analysis | 成功生成报告，provider记录为deepseek |
| T-07 | Token统计正确 | DeepSeek返回usage数据 | 检查返回的token数量 | prompt_tokens、completion_tokens、total_tokens均有值 |
| T-08 | 成本计算正确 | 已知token数量 | 检查total_cost_usd | 成本约为tokens/1M*0.02美元 |

### 5.2 验收标准
- [ ] F-01: DeepSeekProvider类实现完成
- [ ] F-02: create_provider支持deepseek类型
- [ ] F-03: 配置文件包含deepseek配置项
- [ ] F-04: 支持DEEPSEEK_API_KEY环境变量
- [ ] 思考模式(thinking)配置支持
- [ ] 与现有Provider接口一致
- [ ] 单元测试通过
- [ ] 集成测试通过
- [ ] 代码审查通过
- [ ] 配置文件自动备份机制正常

### 5.3 测试命令
```bash
# 1. 设置环境变量
export DEEPSEEK_API_KEY="your-test-api-key"

# 2. 单元测试
python -c "
from pipeline.ai_analyst import create_provider, _load_config

# 测试工厂方法
config = _load_config()
config['llm']['provider'] = 'deepseek'
provider = create_provider(config)
print(f'Provider类型: {type(provider).__name__}')
print(f'模型: {provider.model}')
"

# 3. 完整流程测试
python -c "
from pipeline.ai_analyst import run_analysis
result = run_analysis('morning')
print(f'状态: {result[\"status\"]}')
print(f'报告ID: {result.get(\"report_id\")}')
if result['status'] == 'success':
    print(f'Token使用: {result[\"usage\"]}')
"

# 4. 数据库验证
python -c "
import sqlite3
conn = sqlite3.connect('data/ai_analyst.db')
conn.row_factory = sqlite3.Row
cur = conn.cursor()
cur.execute('SELECT llm_provider, llm_model FROM analysis_reports ORDER BY id DESC LIMIT 1')
r = cur.fetchone()
print(f'Provider: {r[\"llm_provider\"]}')
print(f'Model: {r[\"llm_model\"]}')
conn.close()
"
```

---

## 六、实施计划

### 6.1 里程碑
| 阶段 | 内容 | 预计完成 |
|------|------|----------|
| 设计 | 完成技术方案设计 | 2026-05-06 |
| 开发 | DeepSeekProvider类实现、工厂方法更新 | 2026-05-06 |
| 测试 | 单元测试、集成测试 | 2026-05-06 |
| 上线 | 配置部署、验证 | 2026-05-07 |

### 6.2 依赖与风险
**依赖：**
- openai库已安装（现有环境已满足）
- DeepSeek API Key（需从 [平台申请](https://platform.deepseek.com/)）

**风险：**
- DeepSeek API可能存在限流或不可用 → 已有降级方案（切换回zhipu/openai）
- 模型名称未来可能变更 → 配置化，易于修改
- 成本超出预期 → 监控token使用，考虑回退到flash模型

---

## 七、使用文档

### 7.1 快速开始

#### 步骤1：获取API Key
1. 访问 [DeepSeek开放平台](https://platform.deepseek.com/)
2. 注册/登录账号
3. 进入API Keys页面，创建新的API Key
4. 复制API Key

#### 步骤2：配置环境变量（推荐）
```bash
# 添加到 ~/.bashrc 或 ~/.zshrc
export DEEPSEEK_API_KEY="sk-xxxxxxxxxxxxxxxx"

# 重新加载配置
source ~/.bashrc  # 或 source ~/.zshrc
```

#### 步骤3：修改配置文件
编辑 `config/ai_analyst.yaml`：
```yaml
llm:
  provider: deepseek  # 修改为 deepseek
  deepseek:
    api_key: ${DEEPSEEK_API_KEY}  # 使用环境变量
    model: deepseek-v4-flash
    max_tokens: 4096
    temperature: 0.3
    thinking:
      type: enabled
      reasoning_effort: high
```

#### 步骤4：验证配置
```bash
# 激活虚拟环境
source ~/python_env/B1_RATE/bin/activate

# 测试AI解读
python -c "
from pipeline.ai_analyst import run_analysis
result = run_analysis('morning')
print(result)
"
```

#### 步骤5：查看报告
在大盘云图Web页面查看AI解读报告，确认provider显示为"deepseek"。

### 7.2 配置参数
| 参数 | 必需 | 说明 | 默认值 |
|------|------|------|--------|
| provider | 是 | LLM提供商，设置为"deepseek" | zhipu |
| api_key | 是 | DeepSeek API Key，支持环境变量 | - |
| model | 是 | 模型名称：deepseek-v4-flash / deepseek-v4-pro | deepseek-v4-flash |
| max_tokens | 否 | 最大生成token数 | 4096 |
| temperature | 否 | 采样温度，0-2之间，越低越确定 | 0.3 |
| thinking.type | 否 | 思考模式：enabled / disabled | disabled |
| thinking.reasoning_effort | 否 | 推理强度：low / medium / high | medium |

### 7.3 常见问题

**Q: DeepSeek和OpenAI有什么区别？**
A: DeepSeek是量化幻方旗下的大模型，在金融投资分析领域具有优势。API格式完全兼容OpenAI，但价格更具竞争力，且支持思考模式(thinking)。

**Q: 如何选择deepseek-v4-flash和deepseek-v4-pro？**
A:
- `deepseek-v4-flash`：高性价比，适合高频调用场景（如每日定时分析）
- `deepseek-v4-pro`：更强推理能力，适合复杂分析场景

**Q: 思考模式(thinking)是什么？**
A: DeepSeek特有的功能，让模型在回答前进行内部推理。启用后可以生成更深入的分析，但会增加响应时间和token消耗。

**Q: API调用失败怎么办？**
A: 检查以下几点：
1. API Key是否正确设置
2. 账户余额是否充足
3. 网络连接是否正常
4. 查看日志 `data/logs/ai_analyst.log`

**Q: 如何切换回其他Provider？**
A: 修改配置文件中的 `provider` 字段：
```yaml
llm:
  provider: zhipu  # 或 openai
```

---

## 八、变更记录

| 日期 | 版本 | 变更内容 | 变更人 |
|------|------|----------|--------|
| 2026-05-06 | v1.0 | 初始版本，完成需求文档 | AI |

---

## 附录

### A. DeepSeek API 参考资料

- **官方文档**: [https://api-docs.deepseek.com/zh-cn/](https://api-docs.deepseek.com/zh-cn/)
- **开放平台**: [https://platform.deepseek.com/](https://platform.deepseek.com/)
- **价格说明**: [https://api-docs.deepseek.com/zh-cn/pricing](https://api-docs.deepseek.com/zh-cn/pricing)
- **模型对比**:
  | 模型 | 上下文 | 最大输出 | 价格（输入） | 价格（输出） |
  |------|--------|----------|-------------|-------------|
  | deepseek-v4-flash | 1M | 384K | ¥0.14/1M tokens | ¥0.28/1M tokens |
  | deepseek-v4-pro | 1M | 384K | ¥2.80/1M tokens | ¥8.40/1M tokens |

### B. 相关需求文档

- @needs/00033-AI行情解读功能优化.md
- @needs/00032-AI行情解读功能.md

---

<!-- 模板使用说明：
1. 删除不需要的章节，保留核心内容
2. P0=必须有, P1=应该有, P2=可以有
3. 复杂需求拆分为多个子需求文档
4. 编号规则: S-{序号}-{变更类型}(A=新增/M=修改/D=删除)
-->
