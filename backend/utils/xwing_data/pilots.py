import json
from functools import lru_cache
from ...data_structures.data_source import DataSource
from .core import get_data_dir

@lru_cache(maxsize=4)
def load_all_pilots(source: DataSource = DataSource.XWA) -> dict:
    """Load all pilots from all factions. Returns dict mapping xws ID to pilot info."""
    data_dir = get_data_dir(source)
    pilots_dir = data_dir / "pilots"
    
    if not pilots_dir.exists():
        return {}
    
    all_pilots = {}
    
    for faction_dir in pilots_dir.iterdir():
        if not faction_dir.is_dir():
            continue
        
        for ship_file in faction_dir.glob("*.json"):
            try:
                with open(ship_file, "r", encoding="utf-8") as f:
                    ship_data = json.load(f)
                
                ship_name = ship_data.get("name", "Unknown Ship")
                ship_icon = ship_data.get("icon", "")
                faction = ship_data.get("faction", "")
                ship_size = ship_data.get("size", "Small")
                
                # Parse ship-level stats from stats array
                ship_stats_raw = ship_data.get("stats", [])
                stats_flat = {}
                # Per-arc attack values for arc-specific filtering (OR between arcs)
                ship_arcs: dict[str, int] = {}
                for s_entry in ship_stats_raw:
                    stat_type = s_entry.get("type")
                    if stat_type in ("hull", "shields", "agility"):
                        stats_flat[stat_type] = s_entry.get("value", 0)
                    elif stat_type == "attack":
                        val = int(s_entry.get("value", 0) or 0)
                        stats_flat["attack"] = max(stats_flat.get("attack", 0), val)
                        arc_name = s_entry.get("arc")
                        if arc_name:
                            ship_arcs[arc_name] = val
                
                for pilot in ship_data.get("pilots", []):
                    xws_id = pilot.get("xws", "")
                    if xws_id:
                        # Store pilot's legal upgrade slots (used to filter compatible upgrades on detail page)
                        raw_slots = pilot.get("slots") or []
                        normalized_slots = [str(s).strip().lower() for s in raw_slots if s]
                        canonical_slots = [str(s).strip() for s in raw_slots if s]
                        # Effective actions: pilot shipActions override ship defaults if present
                        eff_actions = pilot.get("shipActions") if pilot.get("shipActions") is not None else ship_data.get("actions", [])
                        # Effective stats: standard-loadout / scenario pilots can
                        # override the chassis stat line (shipStats or stats).
                        pilot_stats_raw = pilot.get("stats") or pilot.get("shipStats") or ship_stats_raw
                        p_stats_flat = {}
                        p_arcs: dict[str, int] = {}
                        for s_entry in pilot_stats_raw or []:
                            stat_type = s_entry.get("type")
                            if stat_type in ("hull", "shields", "agility"):
                                p_stats_flat[stat_type] = s_entry.get("value", 0)
                            elif stat_type == "attack":
                                val = int(s_entry.get("value", 0) or 0)
                                p_stats_flat["attack"] = max(p_stats_flat.get("attack", 0), val)
                                arc_name = s_entry.get("arc")
                                if arc_name:
                                    p_arcs[arc_name] = val
                        if not p_stats_flat:
                            p_stats_flat = dict(stats_flat)
                            p_arcs = dict(ship_arcs)
                        standard_loadout = pilot.get("standardLoadout")
                        if standard_loadout is None:
                            standard_loadout = None
                        elif isinstance(standard_loadout, list):
                            standard_loadout = [str(x) for x in standard_loadout if x]
                        else:
                            standard_loadout = []
                        all_pilots[xws_id] = {
                            "name": pilot.get("name", xws_id),
                            "caption": pilot.get("caption", ""),
                            "ship": ship_name,
                            "ship_xws": ship_data.get("xws", ""),
                            "ship_icon": ship_icon,
                            "faction": faction,
                            "image": pilot.get("image", ""),
                            "artwork": pilot.get("artwork", ""),
                            "initiative": pilot.get("initiative", 0),
                            "cost": pilot.get("cost", 0),
                            "loadout": pilot.get("loadout", 0),
                            "ability": pilot.get("ability", ""),
                            "text": pilot.get("text", ""),
                            "slots": normalized_slots,
                            "slots_canonical": canonical_slots,
                            # Keywords / charges / force for YASB-style filters
                            "keywords": [str(k).strip() for k in (pilot.get("keywords") or []) if k],
                            "charges": pilot.get("charges"),
                            "force": pilot.get("force"),
                            # Effective ship actions (for Action / Linked Action filtering)
                            "ship_actions": eff_actions,
                            "ship_ability": pilot.get("shipAbility"),
                            # Effective ship stats for filtering and builder rules
                            "hull": p_stats_flat.get("hull"),
                            "shields": p_stats_flat.get("shields"),
                            "agility": p_stats_flat.get("agility"),
                            "attack": p_stats_flat.get("attack"),
                            "ship_arcs": p_arcs,
                            "size": ship_size,
                            "limited": pilot.get("limited", 0),
                            "restricted": pilot.get("restricted", 0) or 0,
                            "standard": bool(pilot.get("standard", False)),
                            "extended": bool(pilot.get("extended", False)),
                            # Standard Loadout pilots carry a fixed list of upgrades
                            # (None means the pilot is a normal, customizable card).
                            "standard_loadout": standard_loadout,
                            "wildspace": pilot.get("wildspace", False),
                            "epic": pilot.get("epic", False),
                            "valid_in_standard": bool(pilot.get("standard", False)),
                        }
            except Exception:
                continue
    return all_pilots

PACK_SUFFIXES = [
    "-armedanddangerous",
    "-evacuationofdqar",
    "-battleoverendor",
    "-battleofyavin",
    "-siegeofcoruscant",
    "-alphastrike",
    "-lsl",
]

def get_pilot_info(xws_pilot: str, source: DataSource = DataSource.XWA) -> dict | None:
    """Get full pilot info from XWS ID."""
    pilots = load_all_pilots(source)
    if xws_pilot in pilots:
        return pilots[xws_pilot]

    # Try fallback stripping of pack/variant suffixes
    clean_id = xws_pilot
    for suf in PACK_SUFFIXES:
        if clean_id.endswith(suf):
            clean_id = clean_id[:-len(suf)]
    
    if clean_id in pilots:
        base_p = pilots[clean_id]
        return {**base_p, "xws": xws_pilot}

    return None

def get_pilot_name(xws_pilot: str) -> str:
    """Get human-readable pilot name from XWS ID (uses Default XWA source for name lookup)."""
    pilot = get_pilot_info(xws_pilot)
    return pilot["name"] if pilot else xws_pilot

def get_pilot_image(xws_pilot: str, source: DataSource = DataSource.XWA) -> str:
    """Get pilot card image URL from XWS ID."""
    pilot = get_pilot_info(xws_pilot, source)
    return pilot.get("image", "") if pilot else ""

def search_pilot(query: str) -> list[dict]:
    """Search pilots by name or XWS ID (partial match). Uses XWA default."""
    pilots = load_all_pilots()
    query_lower = query.lower()
    
    results = []
    for xws_id, pilot in pilots.items():
        if query_lower in xws_id.lower() or query_lower in pilot["name"].lower():
            results.append({"xws": xws_id, **pilot})
    
    return results[:20]
