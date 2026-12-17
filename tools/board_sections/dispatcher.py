"""Раздел «Диспетчер» доски: живость диспетчера харнесса 3.0 и пауза (H-171).

Проект `docs/harness3/architecture.md`, «Диспетчер»: живость диспетчера видна
на доске, устаревшая метка — красная строка. Метку (`[harness3]
heartbeat_file`) диспетчер пишет каждый опрос; старше
`harness_dispatcher.STALE_SECONDS` — диспетчер молчит, и ни одна роль не
запустится, пока его не поднимут (задание Планировщика, хук `SessionStart`).
Возраст метки страница пересчитывает сама от `beat`, чтобы строка краснела и
между сборками снимка.

Здесь только живость, пауза и аренды строкой; блоки PRD с агентами —
раздел «Harness runtime» (H-172).
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import harness_config
import harness_dispatcher

NAME = "dispatcher"
TITLE = "Диспетчер"
ORDER = 15


def collect(root: Path, config: Any) -> dict[str, Any]:
    del config
    beat = harness_dispatcher.liveness(root)
    settings = harness_config.load(root).harness3_settings()
    leases = harness_dispatcher.read_leases(harness_dispatcher.Paths.of(root, settings).leases)
    incomplete = []
    if beat.state == harness_dispatcher.ABSENT:
        incomplete.append("метки живости нет: диспетчер не запускался или метка не читается")
    return {
        "data": {
            "state": beat.state,
            "alive": beat.alive,
            "beat": None if beat.beat is None else round(beat.beat * 1000),
            "pid": beat.pid,
            "paused": beat.paused,
            "stale_seconds": harness_dispatcher.STALE_SECONDS,
            "leases": [
                {
                    "key": lease.key,
                    "role": lease.role,
                    "kind": lease.kind,
                    "prds": lease.prds,
                    "pid": lease.pid,
                    "stopped": lease.stopped,
                    "failures": lease.failures,
                }
                for lease in leases.values()
            ],
        },
        "incomplete": incomplete,
    }
