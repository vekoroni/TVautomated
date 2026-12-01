"""Where the live Lane B folder is (WP02, ACK 1 Dec 2026, decision 5 (a)).

Since 29 Nov 2026 the macro inputs run from the release checkout. Its board step resolved the Lane B folder from its own
location and wrote macro_live with 0 rows there, while the live repo's copy went stale. config/lane_b_paths_v1.json names
the live folder once; a folder that cannot be used is reported, never written into silently.
"""
from __future__ import annotations

import json
from pathlib import Path

CONFIG_NAME = "lane_b_paths_v1.json"


def workaround_root(checkout_root: Path, config_path: Path | None = None) -> tuple[Path | None, str]:
    """(the live Lane B folder, "") or (None, why). Uses the config's workaround_root, else the checkout's own folder."""
    checkout_root = Path(checkout_root)
    config_path = Path(config_path) if config_path else checkout_root / "config" / CONFIG_NAME
    configured = None
    if config_path.is_file():
        try:
            configured = json.loads(config_path.read_text(encoding="utf-8-sig")).get("workaround_root")
        except ValueError as error:
            return None, f"{config_path} unreadable: {error}"
    root = Path(configured) if configured else checkout_root / "data" / "scratch" / "workaround"
    if not (root / "handoff").is_dir():
        return None, (f"Lane B folder {root} has no handoff folder"
                      + ("" if configured else f"; set workaround_root in {config_path}"))
    return root, ""
