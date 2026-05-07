# 配置设置说明

## 首次使用前配置

### 1. LLM配置

将 `config/llm.yaml.example` 复制为 `config/llm.yaml`，并填入你的API密钥：

```bash
cp config/llm.yaml.example config/llm.yaml
```

支持的提供商：
- **OpenAI**: 填入 `openai.api_key`
- **DeepSeek**: 填入 `deepseek.api_key`
- **智谱AI**: 填入 `zhipu.api_key`

### 2. 数据源配置

将 `config/fetch_kline.yaml.example` 复制为 `config/fetch_kline.yaml`：

```bash
cp config/fetch_kline.yaml.example config/fetch_kline.yaml
```

如果使用Tushare数据源，需要填入你的token。
默认使用腾讯财经数据源，无需配置即可使用。

### 3. Web界面配置

将 `.streamlit/config.toml.example` 复制为 `.streamlit/config.toml`：

```bash
cp .streamlit/config.toml.example .streamlit/config.toml
```

生成密码哈希（在Python中运行）：

```python
import hashlib
password = "你的密码"
print(hashlib.sha256(password.encode()).hexdigest())
```

将生成的哈希值填入配置文件。

## 其他配置文件

其他配置文件（如 `stock_rater.yaml`、`position_helper.yaml` 等）可以直接使用，包含默认配置参数。
