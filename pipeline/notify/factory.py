"""通知工厂"""
import logging
from typing import Dict, List
from .base import BaseNotifier, MultiChannelNotifier
from .wecom import WecomNotifier
from .wechat import WechatNotifier
from .email import EmailNotifier

logger = logging.getLogger(__name__)


class NotifierFactory:
    """通知器工厂"""

    _notifier_classes = {
        "wecom": WecomNotifier,
        "wechat": WechatNotifier,
        "email": EmailNotifier,
    }

    @classmethod
    def register_notifier(cls, notifier_type: str, notifier_class: type):
        """注册新的通知器类型"""
        cls._notifier_classes[notifier_type] = notifier_class
        logger.info(f"注册通知器类型: {notifier_type}")

    @classmethod
    def create(cls, config: Dict) -> MultiChannelNotifier:
        """根据配置创建多渠道通知器"""
        notify_config = config.get("notify", {})
        channels_config = notify_config.get("channels", [])

        if not channels_config:
            logger.warning("未配置任何通知渠道")
            return MultiChannelNotifier([])

        channels: List[BaseNotifier] = []
        for ch_config in channels_config:
            ch_type = ch_config.get("type")
            if not ch_type:
                logger.warning(f"通知渠道缺少 type 配置: {ch_config}")
                continue

            notifier_class = cls._notifier_classes.get(ch_type)
            if not notifier_class:
                logger.warning(f"未知的通知渠道类型: {ch_type}")
                continue

            try:
                notifier = notifier_class(ch_config)
                channels.append(notifier)
                logger.info(f"创建通知器: {ch_type} (启用: {notifier.enabled})")
            except Exception as e:
                logger.error(f"创建通知器失败 {ch_type}: {e}")

        return MultiChannelNotifier(channels)
