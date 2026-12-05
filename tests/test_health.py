from __future__ import annotations

import time

import bot.health as health


def test_beat_updates_timestamp():
    health._last_beat = time.monotonic() - 1000
    health.beat()
    assert time.monotonic() - health._last_beat < 1.0


def test_silence_detection_logic():
    # Сторож выходит, когда тишина дольше порога — проверяем само условие
    max_silence = 600.0
    health._last_beat = time.monotonic() - 10
    assert (time.monotonic() - health._last_beat) <= max_silence
    health._last_beat = time.monotonic() - 700
    assert (time.monotonic() - health._last_beat) > max_silence
