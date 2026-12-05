from __future__ import annotations

import logging
import os
import threading
import time

logger = logging.getLogger(__name__)

# Время последнего успешно завершённого цикла опроса (монотонные секунды).
# Пишется из event loop, читается из потока-сторожа — float-присваивание
# атомарно под GIL, поэтому отдельный лок не нужен.
_last_beat = time.monotonic()


def beat() -> None:
    global _last_beat
    _last_beat = time.monotonic()


def start_watchdog(max_silence: float, check_every: float = 30.0) -> None:
    """Сторож в демон-потоке: если цикл опроса молчит дольше max_silence,
    значит процесс завис (голодание event loop, повисший сетевой вызов и т.п.).
    Тогда жёстко выходим, и Docker (restart: unless-stopped) поднимет заново.

    Поток не зависит от event loop, поэтому срабатывает даже когда тот мёртв.
    """

    def loop() -> None:
        while True:
            time.sleep(check_every)
            silent = time.monotonic() - _last_beat
            if silent > max_silence:
                logger.critical(
                    "Watchdog: опрос молчит %.0f сек (порог %.0f) — "
                    "перезапускаю процесс",
                    silent,
                    max_silence,
                )
                os._exit(1)

    threading.Thread(target=loop, name="watchdog", daemon=True).start()
    logger.info("Watchdog запущен: порог тишины %.0f сек", max_silence)
