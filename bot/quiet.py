from __future__ import annotations

import logging
from datetime import datetime
from typing import Optional, Tuple
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from bot.config import QUIET_HOURS, TZ_NAME

logger = logging.getLogger(__name__)


def quiet_key(chat_id: int) -> str:
    """Ключ настройки «тихие часы» в таблице settings — отдельный для каждого чата."""
    return f"quiet:{chat_id}"


def parse_quiet_hours(raw: str) -> Optional[Tuple[int, int]]:
    """Разбирает диапазон вида "23-8"; мусор -> None."""
    try:
        start_text, end_text = raw.split("-", 1)
        start, end = int(start_text), int(end_text)
    except ValueError:
        logger.warning("Некорректный QUIET_HOURS=%r — тихие часы отключены", raw)
        return None
    if not (0 <= start <= 23 and 0 <= end <= 23):
        logger.warning("QUIET_HOURS=%r вне диапазона 0-23 — тихие часы отключены", raw)
        return None
    return start, end


def _now() -> datetime:
    try:
        return datetime.now(ZoneInfo(TZ_NAME))
    except ZoneInfoNotFoundError:
        logger.warning("Часовой пояс %r не найден, использую UTC", TZ_NAME)
        return datetime.utcnow()


def is_quiet_now(now: Optional[datetime] = None) -> bool:
    hours = parse_quiet_hours(QUIET_HOURS)
    if hours is None:
        return False
    start, end = hours
    hour = (now or _now()).hour
    if start <= end:
        return start <= hour < end
    # Диапазон через полночь, например 23-8
    return hour >= start or hour < end
