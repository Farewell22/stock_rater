"""通知基类定义"""
import logging
import requests
from abc import ABC, abstractmethod
from typing import Dict, List, Optional

logger = logging.getLogger(__name__)


class BaseNotifier(ABC):
    """通知器基类"""

    def __init__(self, config: Dict):
        self.config = config
        self.enabled = config.get("enabled", True)
        self.name = config.get("name", self.__class__.__name__)
        self.timeout = config.get("timeout", 10)
        self.max_retries = config.get("max_retries", 3)

    @abstractmethod
    def send(self, title: str, content: str) -> bool:
        """发送通知"""
        pass

    def _send_request(self, url: str, payload: Dict, headers: Optional[Dict] = None) -> bool:
        """发送HTTP请求"""
        for attempt in range(self.max_retries):
            try:
                response = requests.post(
                    url,
                    json=payload,
                    headers=headers,
                    timeout=self.timeout
                )
                if response.status_code == 200:
                    return True
                logger.warning(
                    f"通知请求失败: {response.status_code} - {response.text}"
                )
            except requests.RequestException as e:
                logger.error(f"通知请求异常 (尝试 {attempt + 1}/{self.max_retries}): {e}")
                if attempt < self.max_retries - 1:
                    continue
                return False
        return False


class MultiChannelNotifier:
    """多渠道通知器：支持同时向多个渠道发送通知"""

    def __init__(self, channels: List[BaseNotifier]):
        self.channels = channels
        self.enabled_channels = [ch for ch in channels if ch.enabled]

    def send_all(self, title: str, content: str) -> Dict[str, bool]:
        """向所有启用的渠道发送通知"""
        results = {}
        for channel in self.enabled_channels:
            try:
                results[channel.name] = channel.send(title, content)
            except Exception as e:
                logger.error(f"渠道 {channel.name} 发送失败: {e}")
                results[channel.name] = False
        return results
