"""YASB internal card-id lookup used for ?d= URL encoding.

YASB's serialization format (v10) references internal numeric card ids, not
XWS ids. The mapping is generated from YASB's published xwingcontent data and
keyed by this project's canonical XWS ids. Standard Loadout fixed upgrades are
intentionally omitted: YASB equips them automatically from the pilot card.
"""
from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path
from typing import Any

_IDS_PATH = Path(__file__).with_name("yasb_ids.json")


@lru_cache(maxsize=1)
def load_yasb_ids() -> dict[str, Any]:
    with _IDS_PATH.open("r", encoding="utf-8") as handle:
        data = json.load(handle)
    return {
        "source": data.get("source") or {},
        "pilots": {str(k): int(v) for k, v in (data.get("pilots") or {}).items()},
        "upgrades": {str(k): int(v) for k, v in (data.get("upgrades") or {}).items()},
        "upgrade_alias_xws": {
            str(k): str(v) for k, v in (data.get("upgrade_alias_xws") or {}).items()
        },
    }
