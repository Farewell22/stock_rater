# -*- coding: utf-8 -*-
"""
LLM 客户端共享模块

提供统一的 LLM Provider 抽象，支持 ZhipuAI、OpenAI 等多个提供商。
从 ai_analyst.py 中提取，供项目各模块共享使用。
"""
from __future__ import annotations

import logging
from abc import ABC, abstractmethod
from dataclasses import dataclass
from pathlib import Path
from typing import Any

_PROJECT_ROOT = Path(__file__).resolve().parent.parent
_LLM_CONFIG_PATH = _PROJECT_ROOT / "config" / "llm.yaml"
_AI_ANALYST_CONFIG_PATH = _PROJECT_ROOT / "config" / "ai_analyst.yaml"

logger = logging.getLogger(__name__)

_migration_done = False


# ── 配置值解析 ──────────────────────────────────────────────


def _resolve_config_value(value: str) -> str:
    """解析配置值，直接返回实际填写的内容"""
    return value or ""


# ── LLM Provider 抽象 ──────────────────────────────────────


@dataclass
class LLMResponse:
    """LLM 响应封装"""
    content: str
    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0
    total_cost_usd: float = 0.0
    reasoning_content: str = ""  # DeepSeek thinking 模式的思考过程


class LLMProvider(ABC):
    """LLM Provider 抽象基类"""

    def __init__(self, config: dict[str, Any]):
        self.config = config
        self.model = config.get("model", "")
        self.max_tokens = config.get("max_tokens", 4096)
        self.temperature = config.get("temperature", 0.3)

    @abstractmethod
    def chat(self, system_prompt: str, user_prompt: str) -> LLMResponse:
        """发送聊天请求"""
        pass

    @abstractmethod
    def chat_messages(self, messages: list[dict[str, str]]) -> LLMResponse:
        """发送多轮对话请求

        Args:
            messages: 消息列表，每条为 {"role": "system"|"user"|"assistant", "content": "..."}

        Returns:
            LLMResponse 对象
        """
        pass


class ZhipuProvider(LLMProvider):
    """智谱AI GLM Provider"""

    def __init__(self, config: dict[str, Any]):
        super().__init__(config)
        api_key = _resolve_config_value(config.get("api_key", ""))
        if not api_key:
            raise ValueError("Zhipu API key 未配置，请在「⚙️ 配置管理 → 🤖 LLM配置」中填写")
        from zhipuai import ZhipuAI
        self.client = ZhipuAI(api_key=api_key)
        logger.info(f"ZhipuProvider 初始化完成: model={self.model}")

    def chat(self, system_prompt: str, user_prompt: str) -> LLMResponse:
        messages = [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ]
        try:
            response = self.client.chat.completions.create(
                model=self.model,
                messages=messages,
                temperature=self.temperature,
                max_tokens=self.max_tokens,
            )
            content = response.choices[0].message.content

            # Token 计数（智谱返回）
            usage = response.usage
            prompt_tokens = usage.prompt_tokens if usage else 0
            completion_tokens = usage.completion_tokens if usage else 0
            total_tokens = usage.total_tokens if usage else 0

            # 成本估算（glm-4-flash 约 0.1元/1M tokens，保守估算）
            cost_usd = (prompt_tokens + completion_tokens) / 1_000_000 * 0.015

            return LLMResponse(
                content=content,
                prompt_tokens=prompt_tokens,
                completion_tokens=completion_tokens,
                total_tokens=total_tokens,
                total_cost_usd=cost_usd,
            )
        except Exception as e:
            logger.error(f"Zhipu API 调用失败: {e}")
            raise

    def chat_messages(self, messages: list[dict[str, str]]) -> LLMResponse:
        """发送多轮对话请求"""
        try:
            response = self.client.chat.completions.create(
                model=self.model,
                messages=messages,
                temperature=self.temperature,
                max_tokens=self.max_tokens,
            )
            content = response.choices[0].message.content

            # Token 计数（智谱返回）
            usage = response.usage
            prompt_tokens = usage.prompt_tokens if usage else 0
            completion_tokens = usage.completion_tokens if usage else 0
            total_tokens = usage.total_tokens if usage else 0

            # 成本估算（glm-4-flash 约 0.1元/1M tokens，保守估算）
            cost_usd = (prompt_tokens + completion_tokens) / 1_000_000 * 0.015

            return LLMResponse(
                content=content,
                prompt_tokens=prompt_tokens,
                completion_tokens=completion_tokens,
                total_tokens=total_tokens,
                total_cost_usd=cost_usd,
            )
        except Exception as e:
            logger.error(f"Zhipu API 多轮调用失败: {e}")
            raise


class OpenAIProvider(LLMProvider):
    """OpenAI Provider (兼容 Azure、代理及各类 OpenAI 格式 API)

    支持 thinking 模式（兼容的 API 如 DeepSeek、o1 等支持 reasoning_content）。
    """

    def __init__(self, config: dict[str, Any]):
        super().__init__(config)
        self.thinking_enabled = config.get("thinking", False)
        api_key = _resolve_config_value(config.get("api_key", ""))
        if not api_key:
            raise ValueError("OpenAI API key 未配置，请在「⚙️ 配置管理 → 🤖 LLM配置」中填写")
        from openai import OpenAI
        client_kwargs = {"api_key": api_key}
        base_url = config.get("base_url", "")
        if base_url:
            client_kwargs["base_url"] = base_url
        self.client = OpenAI(**client_kwargs)
        logger.info(
            f"OpenAIProvider 初始化完成: model={self.model}, "
            f"base_url={base_url or 'default'}, thinking={self.thinking_enabled}"
        )

    def chat(self, system_prompt: str, user_prompt: str) -> LLMResponse:
        messages = [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ]
        try:
            kwargs = dict(
                model=self.model,
                messages=messages,
                temperature=self.temperature,
                max_tokens=self.max_tokens,
            )
            # thinking 模式（兼容支持 reasoning_content 的 API）
            extra_body = {}
            if self.thinking_enabled:
                extra_body["thinking"] = {"type": "enabled"}

            response = self.client.chat.completions.create(**kwargs, extra_body=extra_body)
            choice = response.choices[0].message
            content = choice.content

            # 提取 reasoning_content（兼容支持 thinking 的 API）
            reasoning_content = ""
            if hasattr(choice, "reasoning_content") and choice.reasoning_content:
                reasoning_content = choice.reasoning_content

            usage = response.usage
            prompt_tokens = usage.prompt_tokens if usage else 0
            completion_tokens = usage.completion_tokens if usage else 0
            total_tokens = usage.total_tokens if usage else 0

            # 成本估算（GPT-4o 约 $2.5/1M input + $10/1M output，保守估算）
            cost_usd = (prompt_tokens / 1_000_000 * 2.5 +
                       completion_tokens / 1_000_000 * 10.0)

            return LLMResponse(
                content=content,
                prompt_tokens=prompt_tokens,
                completion_tokens=completion_tokens,
                total_tokens=total_tokens,
                total_cost_usd=cost_usd,
                reasoning_content=reasoning_content,
            )
        except Exception as e:
            logger.error(f"OpenAI API 调用失败: {e}")
            raise

    def chat_messages(self, messages: list[dict[str, str]]) -> LLMResponse:
        """发送多轮对话请求"""
        try:
            kwargs = dict(
                model=self.model,
                messages=messages,
                temperature=self.temperature,
                max_tokens=self.max_tokens,
            )
            # thinking 模式（兼容支持 reasoning_content 的 API）
            extra_body = {}
            if self.thinking_enabled:
                extra_body["thinking"] = {"type": "enabled"}

            response = self.client.chat.completions.create(**kwargs, extra_body=extra_body)
            choice = response.choices[0].message
            content = choice.content

            # 提取 reasoning_content（兼容支持 thinking 的 API）
            reasoning_content = ""
            if hasattr(choice, "reasoning_content") and choice.reasoning_content:
                reasoning_content = choice.reasoning_content

            usage = response.usage
            prompt_tokens = usage.prompt_tokens if usage else 0
            completion_tokens = usage.completion_tokens if usage else 0
            total_tokens = usage.total_tokens if usage else 0

            # 成本估算（GPT-4o 约 $2.5/1M input + $10/1M output，保守估算）
            cost_usd = (prompt_tokens / 1_000_000 * 2.5 +
                       completion_tokens / 1_000_000 * 10.0)

            return LLMResponse(
                content=content,
                prompt_tokens=prompt_tokens,
                completion_tokens=completion_tokens,
                total_tokens=total_tokens,
                total_cost_usd=cost_usd,
                reasoning_content=reasoning_content,
            )
        except Exception as e:
            logger.error(f"OpenAI API 多轮调用失败: {e}")
            raise


class DeepSeekProvider(LLMProvider):
    """DeepSeek Provider（量化幻方，OpenAI 兼容格式）

    支持 thinking 模式，启用后响应包含 reasoning_content 思考过程。
    参考: https://api-docs.deepseek.com/zh-cn/
    """

    DEFAULT_BASE_URL = "https://api.deepseek.com"

    def __init__(self, config: dict[str, Any]):
        super().__init__(config)
        self.thinking_enabled = config.get("thinking", False)
        api_key = _resolve_config_value(config.get("api_key", ""))
        if not api_key:
            raise ValueError("DeepSeek API key 未配置，请在「⚙️ 配置管理 → 🤖 LLM配置」中填写")
        from openai import OpenAI
        self.client = OpenAI(
            api_key=api_key,
            base_url=config.get("base_url", self.DEFAULT_BASE_URL),
        )
        logger.info(
            f"DeepSeekProvider 初始化完成: model={self.model}, "
            f"thinking={self.thinking_enabled}"
        )

    def chat(self, system_prompt: str, user_prompt: str) -> LLMResponse:
        messages = [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ]
        try:
            kwargs = dict(
                model=self.model,
                messages=messages,
                temperature=self.temperature,
                max_tokens=self.max_tokens,
            )
            # thinking 模式: 按官方文档传入 extra_body 参数
            extra_body = {}
            if self.thinking_enabled:
                extra_body["thinking"] = {"type": "enabled"}

            response = self.client.chat.completions.create(**kwargs, extra_body=extra_body)
            choice = response.choices[0].message
            content = choice.content

            # 提取 reasoning_content（thinking 模式下存在）
            reasoning_content = ""
            if hasattr(choice, "reasoning_content") and choice.reasoning_content:
                reasoning_content = choice.reasoning_content

            usage = response.usage
            prompt_tokens = usage.prompt_tokens if usage else 0
            completion_tokens = usage.completion_tokens if usage else 0
            total_tokens = usage.total_tokens if usage else 0

            # 成本估算（按 v4-flash 定价: ¥1/1M input, ¥2/1M output ≈ $0.14 + $0.28）
            cost_usd = (
                prompt_tokens / 1_000_000 * 0.14
                + completion_tokens / 1_000_000 * 0.28
            )

            return LLMResponse(
                content=content,
                prompt_tokens=prompt_tokens,
                completion_tokens=completion_tokens,
                total_tokens=total_tokens,
                total_cost_usd=cost_usd,
                reasoning_content=reasoning_content,
            )
        except Exception as e:
            logger.error(f"DeepSeek API 调用失败: {e}")
            raise

    def chat_messages(self, messages: list[dict[str, str]]) -> LLMResponse:
        """发送多轮对话请求"""
        try:
            kwargs = dict(
                model=self.model,
                messages=messages,
                temperature=self.temperature,
                max_tokens=self.max_tokens,
            )
            # thinking 模式: 按官方文档传入 extra_body 参数
            extra_body = {}
            if self.thinking_enabled:
                extra_body["thinking"] = {"type": "enabled"}

            response = self.client.chat.completions.create(**kwargs, extra_body=extra_body)
            choice = response.choices[0].message
            content = choice.content

            # 提取 reasoning_content（thinking 模式下存在）
            reasoning_content = ""
            if hasattr(choice, "reasoning_content") and choice.reasoning_content:
                reasoning_content = choice.reasoning_content

            usage = response.usage
            prompt_tokens = usage.prompt_tokens if usage else 0
            completion_tokens = usage.completion_tokens if usage else 0
            total_tokens = usage.total_tokens if usage else 0

            # 成本估算（按 v4-flash 定价: ¥1/1M input, ¥2/1M output ≈ $0.14 + $0.28）
            cost_usd = (
                prompt_tokens / 1_000_000 * 0.14
                + completion_tokens / 1_000_000 * 0.28
            )

            return LLMResponse(
                content=content,
                prompt_tokens=prompt_tokens,
                completion_tokens=completion_tokens,
                total_tokens=total_tokens,
                total_cost_usd=cost_usd,
                reasoning_content=reasoning_content,
            )
        except Exception as e:
            logger.error(f"DeepSeek API 多轮调用失败: {e}")
            raise


def create_provider(config: dict[str, Any] | None = None) -> LLMProvider:
    """根据配置创建 LLM Provider

    Args:
        config: LLM 配置字典，格式为 {provider: "zhipu", zhipu: {...}, openai: {...}}
                如果为 None，则自动调用 load_llm_config() 读取配置
    """
    if config is None:
        config = load_llm_config()

    provider_name = config.get("provider", "zhipu")
    provider_config = config.get(provider_name, {})

    if provider_name == "zhipu":
        return ZhipuProvider(provider_config)
    elif provider_name == "openai":
        return OpenAIProvider(provider_config)
    elif provider_name == "deepseek":
        return DeepSeekProvider(provider_config)
    else:
        raise ValueError(f"不支持的 LLM provider: {provider_name}")


# ── 配置加载与迁移 ────────────────────────────────────────────


def load_llm_config() -> dict[str, Any]:
    """加载集中式 LLM 配置

    从 config/llm.yaml 读取配置。
    如果文件不存在，自动从 config/ai_analyst.yaml 的 llm 键迁移（一次性）。

    Returns:
        LLM 配置字典，格式为 {provider: "zhipu", zhipu: {...}, openai: {...}}
    """
    global _migration_done

    # 如果 llm.yaml 已存在，直接加载
    if _LLM_CONFIG_PATH.exists():
        import yaml
        with open(_LLM_CONFIG_PATH, "r", encoding="utf-8") as f:
            return yaml.safe_load(f) or {}

    # 一次性迁移：从 ai_analyst.yaml 提取 llm 键
    if not _migration_done and _AI_ANALYST_CONFIG_PATH.exists():
        _migration_done = True
        import yaml

        # 读取 ai_analyst.yaml
        with open(_AI_ANALYST_CONFIG_PATH, "r", encoding="utf-8") as f:
            ai_cfg = yaml.safe_load(f) or {}

        llm_section = ai_cfg.get("llm")
        if llm_section:
            # 构建 llm.yaml
            provider = llm_section.get("provider", "zhipu")

            # 获取各提供商配置，提供默认值
            llm_data = {
                "provider": provider,
                "zhipu": llm_section.get("zhipu", {
                    "api_key": "",
                    "model": "glm-4-flash",
                    "max_tokens": 4096,
                    "temperature": 0.3,
                }),
                "openai": llm_section.get("openai", {
                    "api_key": "",
                    "model": "gpt-4o",
                    "base_url": "",
                    "max_tokens": 4096,
                    "temperature": 0.3,
                    "thinking": False,
                }),
                "deepseek": llm_section.get("deepseek", {
                    "api_key": "",
                    "model": "deepseek-v4-flash",
                    "base_url": "https://api.deepseek.com",
                    "max_tokens": 4096,
                    "temperature": 0.3,
                    "thinking": False,
                }),
            }

            # 写入 llm.yaml
            with open(_LLM_CONFIG_PATH, "w", encoding="utf-8") as f:
                yaml.dump(llm_data, f, allow_unicode=True, default_flow_style=False, sort_keys=False)

            # 从 ai_analyst.yaml 移除 llm 键
            ai_cfg.pop("llm", None)
            with open(_AI_ANALYST_CONFIG_PATH, "w", encoding="utf-8") as f:
                yaml.dump(ai_cfg, f, allow_unicode=True, default_flow_style=False, sort_keys=False)

            logger.info("已从 ai_analyst.yaml 迁移 LLM 配置到 llm.yaml")
            return llm_data

    # 无任何配置时返回默认值
    return {
        "provider": "zhipu",
        "zhipu": {
            "api_key": "",
            "model": "glm-4-flash",
            "max_tokens": 4096,
            "temperature": 0.3,
        },
        "openai": {
            "api_key": "",
            "model": "gpt-4o",
            "base_url": "",
            "max_tokens": 4096,
            "temperature": 0.3,
            "thinking": False,
        },
        "deepseek": {
            "api_key": "",
            "model": "deepseek-v4-flash",
            "base_url": "https://api.deepseek.com",
            "max_tokens": 4096,
            "temperature": 0.3,
            "thinking": False,
        },
    }
