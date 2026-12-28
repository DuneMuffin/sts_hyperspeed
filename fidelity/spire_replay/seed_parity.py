"""Stage 0a out-of-combat seed parity checker against recorded real games.

Replays an Ironclad Act 1 run from Floor 0 (Neow) in sts_hyperspeed using the
recorded seed, ascension, map path, and player decisions, and verifies that the
map, boss, Neow blessing, encounters, events, rewards, chests, shops, and boss
relics match bit-for-bit.

Usage:
    python -m spire_replay.seed_parity recordings/real_<timestamp>.jsonl
"""

import argparse
from collections import Counter
from dataclasses import dataclass
import json
from pathlib import Path
import re
import sys

from . import sts
from .replay import load
from .snapshot import POTION_ALIASES, card_snapshot, monster_key

# Exact order matching sts::Event in include/constants/Events.h.
EVENT_ID_STRINGS = (
    "INVALID",
    "MONSTER",
    "REST",
    "SHOP",
    "TREASURE",
    "NEOW",
    "Accursed Blacksmith",
    "Addict",
    "Back to Basics",
    "Beggar",
    "Big Fish",
    "Bonfire Elementals",
    "Colosseum",
    "Cursed Tome",
    "Dead Adventurer",
    "Designer",
    "Drug Dealer",
    "Duplicator",
    "Face Trader",
    "Falling",
    "Forgotten Altar",
    "Fountain of Cleansing",
    "Ghosts",
    "Golden Idol",
    "Golden Shrine",
    "Golden Wing",
    "Knowing Skull",
    "Lab",
    "Liars Game",
    "Living Wall",
    "Masked Bandits",
    "Match and Keep",
    "Mindbloom",
    "Mushrooms",
    "Mysterious Sphere",
    "Nest",
    "Nloth",
    "Note For Yourself",
    "Purifier",
    "Scrap Ooze",
    "Secret Portal",
    "Sensory Stone",
    "Shining Light",
    "The Cleric",
    "The Joust",
    "The Library",
    "The Mausoleum",
    "The Moai Head",
    "The Woman in Blue",
    "Tomb of Lord Red Mask",
    "Transmorgrifier",
    "Upgrade Shrine",
    "Vampires",
    "WeMeetAgain",
    "Wheel of Change",
    "Winding Halls",
    "World of Goop",
)

_MAP_SYMBOL_MAP = {
    "M": "MONSTER",
    "E": "ELITE",
    "R": "REST",
    "$": "SHOP",
    "?": "EVENT",
    "T": "TREASURE",
}

_BOSS_ALIASES = {
    "Hexaghost": "HEXAGHOST",
    "TheGuardian": "THE_GUARDIAN",
    "The Guardian": "THE_GUARDIAN",
    "SlimeBoss": "SLIME_BOSS",
    "Slime Boss": "SLIME_BOSS",
}


@dataclass
class ParityCheck:
    """Single named seed-parity assertion result."""

    name: str
    ok: bool
    detail: str = ""

    def format_line(self) -> str:
        status = "ok  " if self.ok else "DIFF"
        return f"{self.name:18s}: {status} {self.detail}".rstrip()


def _norm(text: str) -> str:
    return re.sub(r"[^a-z0-9]", "", (text or "").lower())


def _enum_name(val) -> str:
    return getattr(val, "name", str(val))


def _card_sig(card_dict: dict) -> tuple[int, int]:
    snap = card_snapshot(card_dict)
    return int(snap["id"]), int(snap["upgrades"])


def _sim_card_sig(card) -> tuple[int, int]:
    return int(card.id), int(card.upgrade_count)


def _relic_ids(game_state: dict) -> list[int]:
    out = []
    for relic in game_state.get("relics") or []:
        name = relic.get("id") or relic.get("name")
        if name:
            out.append(int(sts.relic_id_from_name(name)))
    return out


def _potion_ids(game_state: dict) -> list[int]:
    out = []
    for pot in game_state.get("potions") or []:
        name = pot.get("id") or pot.get("name") or ""
        name = POTION_ALIASES.get(name, name)
        if not name or name == "EMPTY_POTION_SLOT":
            continue
        out.append(int(sts.potion_id_from_name(name)))
    return out


def _infer_real_encounter(monsters: list[dict], room_type: str) -> str | None:
    keys = [monster_key(m) for m in monsters if monster_key(m)]
    if not keys:
        return None
    counts = Counter(keys)
    n = len(keys)

    single = {
        "JAW_WORM": "JAW_WORM",
        "CULTIST": "CULTIST",
        "SLAVER_BLUE": "BLUE_SLAVER",
        "SLAVER_RED": "RED_SLAVER",
        "BLUE_SLAVER": "BLUE_SLAVER",
        "RED_SLAVER": "RED_SLAVER",
        "LOOTER": "LOOTER",
        "GREMLIN_NOB": "GREMLIN_NOB",
        "THE_GUARDIAN": "THE_GUARDIAN",
        "HEXAGHOST": "HEXAGHOST",
        "SLIME_BOSS": "SLIME_BOSS",
    }
    if n == 1:
        k = keys[0]
        if k in single:
            return single[k]
        if k == "LAGAVULIN":
            return "LAGAVULIN_EVENT" if room_type == "EventRoom" else "LAGAVULIN"
        if k in ("ACID_SLIME_L", "SPIKE_SLIME_L"):
            return "LARGE_SLIME"

    if n == 3 and counts.get("SENTRY") == 3:
        return "THREE_SENTRIES"
    if counts.get("FUNGI_BEAST") == 3 or (room_type == "EventRoom" and counts.get("FUNGI_BEAST", 0) >= 2):
        return "MUSHROOMS_EVENT"
    if n == 2 and counts.get("FUNGI_BEAST") == 2:
        return "TWO_FUNGI_BEASTS"
    if n == 5 and all(k in ("ACID_SLIME_S", "SPIKE_SLIME_S") for k in keys):
        return "LOTS_OF_SLIMES"
    if n == 2 and any(k in ("ACID_SLIME_S", "SPIKE_SLIME_S") for k in keys) and any(
        k in ("ACID_SLIME_M", "SPIKE_SLIME_M") for k in keys
    ):
        return "SMALL_SLIMES"
    if all("LOUSE" in k for k in keys):
        return "TWO_LOUSE" if n == 2 else ("THREE_LOUSE" if n == 3 else None)
    if n >= 3 and all("GREMLIN" in k for k in keys):
        return "GREMLIN_GANG"
    if n == 2:
        thugs = {"BLUE_SLAVER", "RED_SLAVER", "SLAVER_BLUE", "SLAVER_RED", "LOOTER"}
        if any(k in thugs for k in keys):
            return "EXORDIUM_THUGS"
        if any(k in ("FUNGI_BEAST", "JAW_WORM") for k in keys):
            return "EXORDIUM_WILDLIFE"
    return "+".join(keys)


def extract_act1_runs(messages: list[dict]) -> list[list[dict]]:
    """Return lists of game_state dicts for each run starting at Act 1 Floor 0."""
    runs: list[list[dict]] = []
    cur: list[dict] = []
    cur_sig = None
    last_floor = -1

    for msg in messages:
        if not isinstance(msg, dict):
            continue
        gs = msg.get("game_state")
        if not isinstance(gs, dict) or gs.get("seed") is None:
            continue
        sig = (gs.get("seed"), gs.get("class"), gs.get("ascension_level"))
        fl = int(gs.get("floor") or 0)
        if sig != cur_sig or (fl == 0 and last_floor > 0):
            if cur:
                runs.append(cur)
            cur = []
            cur_sig = sig
        cur.append(gs)
        last_floor = fl
    if cur:
        runs.append(cur)

    return [r for r in runs if int(r[0].get("floor") or 0) == 0]


def _extract_map(run_msgs: list[dict]) -> dict[tuple[int, int], tuple[str, list[int]]]:
    map_msg = next((m for m in run_msgs if m.get("act") == 1 and m.get("map")), None)
    if map_msg is None:
        return {}
    nodes = {}
    for n in map_msg["map"]:
        xy = (int(n["x"]), int(n["y"]))
        sym = _MAP_SYMBOL_MAP.get(n.get("symbol"), n.get("symbol"))
        children = sorted(int(c["x"]) for c in n.get("children") or [])
        nodes[xy] = (sym, children)
    return nodes


def _extract_sim_map(gc) -> dict[tuple[int, int], tuple[str, list[int]]]:
    nodes = {}
    for y in range(15):
        for x in range(7):
            kids = sorted(int(k) for k in gc.map_node_children(x, y))
            room = _enum_name(gc.map_node_room(x, y))
            if kids or room != "NONE":
                nodes[(x, y)] = (room, kids)
    return nodes


def _extract_path_xs(run_msgs: list[dict], real_map: dict, floor_obs: dict) -> list[int]:
    """Extract chosen x-coordinate for map rows y=0..14."""
    xy_by_row: dict[int, int] = {}
    for m in run_msgs:
        if int(m.get("act") or 0) != 1 or m.get("screen_type") != "MAP":
            continue
        cur = (m.get("screen_state") or {}).get("current_node") or {}
        x, y = cur.get("x"), cur.get("y")
        if y is not None and 0 <= int(y) <= 14 and x is not None:
            xy_by_row[int(y)] = int(x)

    path: list[int] = []
    max_row = max(xy_by_row.keys(), default=-1)
    for y in range(max_row + 1):
        if y in xy_by_row:
            path.append(xy_by_row[y])
        elif path and (path[-1], y - 1) in real_map:
            # Infer missing row if a poll skipped a MAP frame by matching floor room symbol.
            target_room = {
                "MonsterRoom": "MONSTER",
                "MonsterRoomElite": "ELITE",
                "EventRoom": "EVENT",
                "RestRoom": "REST",
                "ShopRoom": "SHOP",
                "TreasureRoom": "TREASURE",
            }.get(floor_obs.get(y + 1, {}).get("room_type", ""))
            candidates = [
                cx for cx in real_map[(path[-1], y - 1)][1]
                if real_map.get((cx, y), (None,))[0] == target_room
            ]
            if not candidates:
                break
            path.append(candidates[0])
        else:
            break
    return path


def _collect_floor_obs(run_msgs: list[dict]) -> dict[int, dict]:
    """Summarize out-of-combat observations and state deltas per floor."""
    by_floor: dict[int, list[dict]] = {}
    for m in run_msgs:
        act = int(m.get("act") or 1)
        fl = int(m.get("floor") or 0)
        if act == 1 or (act == 2 and fl == 17):
            by_floor.setdefault(fl, []).append(m)

    obs: dict[int, dict] = {}
    for fl, msgs in sorted(by_floor.items()):
        first, last = msgs[0], msgs[-1]
        room_type = first.get("room_type") or ""

        # First combat encounter with non-DEBUG monsters (avoid pre-init placeholders).
        enc = None
        for m in msgs:
            cs = m.get("combat_state")
            if isinstance(cs, dict) and cs.get("monsters"):
                if all(mo.get("intent") != "DEBUG" for mo in cs["monsters"]):
                    enc = _infer_real_encounter(cs["monsters"], room_type)
                    if enc:
                        break

        # Events on this floor
        event_id = None
        for m in msgs:
            if m.get("screen_type") == "EVENT":
                ss = m.get("screen_state") or {}
                if ss.get("event_id"):
                    event_id = ss["event_id"]
                    break

        # Out-of-combat CARD_REWARD offers (skip in-combat Attack/Skill Potion offers).
        card_rewards: list[list[tuple[int, int]]] = []
        seen_cr = set()
        for m in msgs:
            if (
                m.get("screen_type") == "CARD_REWARD"
                and m.get("room_phase") != "COMBAT"
                and not m.get("combat_state")
            ):
                cards = [_card_sig(c) for c in (m.get("screen_state") or {}).get("cards") or []]
                if cards and tuple(cards) not in seen_cr:
                    seen_cr.add(tuple(cards))
                    card_rewards.append(cards)

        # COMBAT_REWARD items: find peak non-empty reward screens (boss Calling Bell adds a second burst).
        reward_bursts: list[dict] = []
        in_rewards = False
        cur_burst: dict = {"gold": 0, "stolen_gold": 0, "relics": [], "potions": [], "sapphire_key": False}
        for m in msgs:
            if m.get("screen_type") == "COMBAT_REWARD" and not m.get("combat_state"):
                rws = (m.get("screen_state") or {}).get("rewards") or []
                if not in_rewards and rws:
                    in_rewards = True
                    cur_burst = {"gold": 0, "stolen_gold": 0, "relics": [], "potions": [], "sapphire_key": False}
                    for rw in rws:
                        rt = rw.get("reward_type")
                        if rt == "GOLD":
                            cur_burst["gold"] += int(rw.get("gold") or 0)
                        elif rt == "STOLEN_GOLD":
                            cur_burst["stolen_gold"] += int(rw.get("gold") or 0)
                        elif rt == "RELIC":
                            rname = (rw.get("relic") or {}).get("id") or (rw.get("relic") or {}).get("name")
                            if rname:
                                cur_burst["relics"].append(int(sts.relic_id_from_name(rname)))
                        elif rt == "POTION":
                            pname = (rw.get("potion") or {}).get("id") or (rw.get("potion") or {}).get("name")
                            if pname:
                                cur_burst["potions"].append(int(sts.potion_id_from_name(pname)))
                        elif rt == "SAPPHIRE_KEY":
                            cur_burst["sapphire_key"] = True
                elif in_rewards and not rws:
                    reward_bursts.append(cur_burst)
                    in_rewards = False
        if in_rewards:
            reward_bursts.append(cur_burst)

        # Boss relic choices (fl=17)
        boss_relics = []
        for m in msgs:
            if m.get("screen_type") == "BOSS_REWARD":
                rels = (m.get("screen_state") or {}).get("relics") or []
                if rels:
                    boss_relics = [
                        int(sts.relic_id_from_name(r.get("id") or r.get("name")))
                        for r in rels
                    ]
                    break

        # Shop contents (if visited & opened)
        shop_cards = []
        for m in msgs:
            if m.get("screen_type") == "SHOP_SCREEN":
                ss = m.get("screen_state") or {}
                cards = ss.get("cards") or []
                if cards:
                    shop_cards = [(_card_sig(c), int(c.get("price") or 0)) for c in cards]
                    break

        obs[fl] = {
            "room_type": room_type,
            "start_deck": Counter(_card_sig(c) for c in first.get("deck") or []),
            "end_deck": Counter(_card_sig(c) for c in last.get("deck") or []),
            "start_relics": _relic_ids(first),
            "end_relics": _relic_ids(last),
            "start_potions": _potion_ids(first),
            "end_potions": _potion_ids(last),
            "start_hp": int(first.get("current_hp") or 0),
            "end_hp": int(last.get("current_hp") or 0),
            "start_max_hp": int(first.get("max_hp") or 0),
            "end_max_hp": int(last.get("max_hp") or 0),
            "start_gold": int(first.get("gold") or 0),
            "end_gold": int(last.get("gold") or 0),
            "encounter": enc,
            "event_id": event_id,
            "card_rewards": card_rewards,
            "reward_bursts": reward_bursts,
            "boss_relics": boss_relics,
            "shop_cards": shop_cards,
        }
    return obs


def _apply_matching_card_select(gc, target_deck: Counter) -> None:
    """Resolve CARD_SELECT to match the real deck change when possible."""
    cur_deck = Counter(_sim_card_sig(c) for c in gc.deck)
    added_or_upgraded = target_deck - cur_deck
    removed = cur_deck - target_deck

    while gc.screen_state == sts.ScreenState.CARD_SELECT and gc.outcome == sts.GameOutcome.UNDECIDED:
        acts = sts.get_legal_game_actions(gc)
        if not acts:
            break
        best_act = acts[0]
        for a in acts:
            g2 = gc.clone()
            a.execute(g2)
            d2 = Counter(_sim_card_sig(c) for c in g2.deck)
            if (d2 - cur_deck) & added_or_upgraded or (cur_deck - d2) & removed:
                best_act = a
                break
        best_act.execute(gc)
        cur_deck = Counter(_sim_card_sig(c) for c in gc.deck)


def _match_neow(gc, target_obs: dict) -> tuple[bool, str]:
    """Find and execute the Neow option matching Floor 0 -> Floor 1 state."""
    target_relics = set(target_obs["start_relics"])
    target_deck = target_obs["start_deck"]
    target_gold = target_obs["start_gold"]
    target_max_hp = target_obs["start_max_hp"]

    acts = sts.get_legal_game_actions(gc)
    for idx, act in enumerate(acts):
        g2 = gc.clone()
        act.execute(g2)
        if g2.screen_state == sts.ScreenState.CARD_SELECT:
            _apply_matching_card_select(g2, target_deck)
        sim_relics = {int(r.id) for r in g2.relics}
        if (
            sim_relics == target_relics
            and g2.gold == target_gold
            and g2.max_hp == target_max_hp
            and (g2.screen_state == sts.ScreenState.MAP_SCREEN or len(g2.deck) == sum(target_deck.values()))
        ):
            act.execute(gc)
            if gc.screen_state == sts.ScreenState.CARD_SELECT:
                _apply_matching_card_select(gc, target_deck)
            extra = [int(r) for r in target_relics if r not in {int(sts.RelicId.BURNING_BLOOD)}]
            return True, f"option {idx} matched (relics={extra}, gold={gc.gold}, max_hp={gc.max_hp})"

    return False, f"no Neow option matched target relics={sorted(target_relics)} gold={target_gold} max_hp={target_max_hp}"


def _inspect_rewards(gc) -> dict:
    """Inspect all GOLD/RELIC/POTION/CARD offers currently on REWARDS screen without dropping potions."""
    gold_items: list[int] = []
    relics: list[int] = []
    potions: list[int] = []
    card_sets: list[list[tuple[int, int]]] = []

    la = sts.get_legal_game_actions(gc)
    for a in la:
        rt = a.rewards_action_type
        if rt == sts.RewardsActionType.GOLD:
            g2 = gc.clone()
            before = g2.gold
            a.execute(g2)
            gold_items.append(g2.gold - before)
        elif rt == sts.RewardsActionType.RELIC:
            g2 = gc.clone()
            before = [int(r.id) for r in g2.relics]
            a.execute(g2)
            relics.extend(int(r.id) for r in g2.relics[len(before):])
        elif rt == sts.RewardsActionType.POTION:
            g2 = gc.clone()
            before = list(g2.potions)
            a.execute(g2)
            for idx_p, val in enumerate(g2.potions):
                if val != 1 and (idx_p >= len(before) or before[idx_p] != val):
                    potions.append(int(val))
        elif rt == sts.RewardsActionType.CARD:
            cr = [_sim_card_sig(c) for c in gc.get_card_reward()]
            if cr and cr not in card_sets:
                card_sets.append(cr)
    return {
        "gold": sum(gold_items),
        "gold_items": gold_items,
        "relics": relics,
        "potions": potions,
        "card_sets": card_sets,
    }


def _drain_rewards_matching(gc, fl_obs: dict) -> tuple[list[dict], list[int]]:
    """Verify & drain REWARDS screen(s), picking any cards added in `fl_obs` while keeping potion belt empty."""
    inspected: list[dict] = []
    # Cards added on this floor vs end_deck - start_deck (minus upgrades)
    added_cards = Counter()
    start_ids = Counter(cid for cid, _ in fl_obs["start_deck"].elements())
    end_ids = Counter(cid for cid, _ in fl_obs["end_deck"].elements())
    for cid, cnt in (end_ids - start_ids).items():
        added_cards[cid] = cnt

    picked_cards: list[int] = []
    guard = 0
    while gc.screen_state == sts.ScreenState.REWARDS and gc.outcome == sts.GameOutcome.UNDECIDED and guard < 20:
        guard += 1
        snap_rew = _inspect_rewards(gc)
        if not inspected:
            inspected.append(snap_rew)

        la = sts.get_legal_game_actions(gc)
        if not la:
            break

        # Take GOLD, RELIC, KEY first; never claim POTION into gc so potion slots stay open for probing.
        take_gold_relic = [
            a for a in la
            if a.rewards_action_type in (sts.RewardsActionType.GOLD, sts.RewardsActionType.RELIC, sts.RewardsActionType.KEY)
        ]
        if take_gold_relic:
            take_gold_relic[0].execute(gc)
            continue

        # Handle CARD reward if present
        card_acts = [a for a in la if a.rewards_action_type == sts.RewardsActionType.CARD]
        if card_acts:
            offered = [_sim_card_sig(c) for c in gc.get_card_reward()]
            picked_act = None
            for idx_c, (cid, upg) in enumerate(offered):
                if added_cards[cid] > 0:
                    cand = next((a for a in card_acts if a.idx2 == idx_c), None)
                    if cand is not None:
                        added_cards[cid] -= 1
                        picked_cards.append(cid)
                        picked_act = cand
                        break
            if picked_act is None:
                picked_act = next((a for a in la if a.rewards_action_type == sts.RewardsActionType.SKIP), la[-1])
            picked_act.execute(gc)
            # If Singing Bowl / next card reward opened, record its card offer too.
            if gc.screen_state == sts.ScreenState.REWARDS:
                nxt = _inspect_rewards(gc)
                for cs in nxt["card_sets"]:
                    if cs not in inspected[0]["card_sets"]:
                        inspected[0]["card_sets"].append(cs)
            continue

        # Only unclaimed POTION(s) + SKIP left -> leave rewards screen cleanly.
        skip_act = next((a for a in la if a.rewards_action_type == sts.RewardsActionType.SKIP), la[-1])
        skip_act.execute(gc)

    return inspected, picked_cards


def check_act1_seed_parity(messages: list[dict]) -> list[ParityCheck]:
    """Check Act 1 out-of-combat seed parity for the Floor-0 Ironclad run in `messages`."""
    runs = extract_act1_runs(messages)
    if not runs:
        return [ParityCheck("recording", False, "no Ironclad Act 1 run starting at floor 0 found")]

    # Prefer the longest Floor-0 Ironclad run if multiple exist.
    ironclad_runs = [r for r in runs if _norm(r[0].get("class", "")) == "ironclad"]
    if not ironclad_runs:
        return [ParityCheck("recording", False, "no Ironclad run starting at floor 0 found")]
    run_msgs = max(ironclad_runs, key=len)

    head = run_msgs[0]
    seed_u64 = int(head["seed"]) & 0xFFFFFFFFFFFFFFFF
    asc = int(head.get("ascension_level") or 0)
    gc = sts.GameContext(sts.CharacterClass.IRONCLAD, seed_u64, asc)
    agent = sts.Agent()
    agent.simulation_count_base = 500
    agent.boss_simulation_multiplier = 3.0

    checks: list[ParityCheck] = []

    # 1. Act 1 Boss
    real_boss = _BOSS_ALIASES.get(head.get("act_boss"), _norm(head.get("act_boss", "")).upper())
    sim_boss = _enum_name(gc.boss)
    checks.append(ParityCheck(
        "boss",
        real_boss == sim_boss,
        f"real={head.get('act_boss')} sim={sim_boss}",
    ))

    # 2. Act 1 Map (normalize row-14 boss edge [3] vs [])
    real_map = _extract_map(run_msgs)
    sim_map = _extract_sim_map(gc)
    norm_real = {k: (r, [] if k[1] == 14 else kids) for k, (r, kids) in real_map.items()}
    only_r = sorted(set(norm_real) - set(sim_map))
    only_s = sorted(set(sim_map) - set(norm_real))
    node_diffs = [k for k in sorted(set(norm_real) & set(sim_map)) if norm_real[k] != sim_map[k]]
    map_ok = not (only_r or only_s or node_diffs)
    checks.append(ParityCheck(
        "map",
        map_ok,
        f"{len(sim_map)}/{len(norm_real)} nodes match (only_real={len(only_r)}, only_sim={len(only_s)}, diffs={len(node_diffs)})",
    ))

    floor_obs = _collect_floor_obs(run_msgs)
    if 1 in floor_obs:
        neow_ok, neow_detail = _match_neow(gc, floor_obs[1])
        checks.append(ParityCheck("neow", neow_ok, neow_detail))

    path_xs = _extract_path_xs(run_msgs, real_map, floor_obs)

    # Helper to fight a battle cleanly in sim while preserving true outcomes.
    def _fight_battle() -> tuple[str, int]:
        pre_gold = gc.gold
        enc_name = _enum_name(gc.encounter)
        # Keep player alive against Act 1 encounters while keeping deck accurate.
        gc.cur_hp = 500
        gc.max_hp = 500
        bc = sts.BattleContext()
        bc.init(gc)
        agent.playout_battle(bc)
        bc.exit_battle(gc)
        return enc_name, gc.gold - pre_gold

    # 3. Traverse Floors 1..15 along exact map path
    for row_y, target_x in enumerate(path_xs):
        fl = row_y + 1
        fl_obs = floor_obs.get(fl, {})
        m_acts = sts.get_legal_game_actions(gc)
        chosen = next((a for a in m_acts if a.idx1 == target_x), None)
        if chosen is None:
            checks.append(ParityCheck(f"fl{fl:02d}.map_step", False, f"node ({target_x}, {row_y}) not legal"))
            break
        chosen.execute(gc)

        # Event room check & resolution
        if fl_obs.get("room_type") == "EventRoom" and fl_obs.get("event_id"):
            sim_ev = EVENT_ID_STRINGS[gc.cur_event] if 0 <= gc.cur_event < len(EVENT_ID_STRINGS) else f"Event#{gc.cur_event}"
            ev_ok = _norm(sim_ev) == _norm(fl_obs["event_id"])
            checks.append(ParityCheck(
                f"fl{fl:02d}.event",
                ev_ok,
                f"real={fl_obs['event_id']} sim={sim_ev}",
            ))
            if gc.screen_state == sts.ScreenState.EVENT_SCREEN:
                la = sts.get_legal_game_actions(gc)
                if not ev_ok:
                    # Leave/decline on divergent event so gold/HP/deck stay clean for subsequent floors.
                    la[-1].execute(gc)
                elif fl_obs.get("encounter") is not None:
                    fight_act = next(
                        (a for a in la if (lambda g: (a.execute(g), g.screen_state == sts.ScreenState.BATTLE)[1])(gc.clone())),
                        la[0],
                    )
                    fight_act.execute(gc)
                else:
                    d_gold = fl_obs["end_gold"] - fl_obs["start_gold"]
                    matched_act = la[-1]
                    for a in la:
                        g2 = gc.clone()
                        a.execute(g2)
                        if (g2.gold - gc.gold) == d_gold:
                            matched_act = a
                            break
                    matched_act.execute(gc)

        # Shop check if visited & opened
        if gc.screen_state == sts.ScreenState.SHOP_ROOM and fl_obs.get("shop_cards"):
            sim_shop = [(_sim_card_sig(c), price) for c, price in gc.get_shop_cards() if price >= 0]
            real_shop = fl_obs["shop_cards"]
            checks.append(ParityCheck(
                f"fl{fl:02d}.shop",
                sim_shop == real_shop,
                f"cards={len(sim_shop)} real={len(real_shop)}",
            ))

        # Drain fights/rewards/chests/rests on floor `fl`
        sim_enc = None
        sim_rew_list = []
        guard = 0
        while gc.screen_state != sts.ScreenState.MAP_SCREEN and gc.outcome == sts.GameOutcome.UNDECIDED and guard < 20:
            guard += 1
            if gc.screen_state == sts.ScreenState.BATTLE:
                sim_enc, _ = _fight_battle()
            elif gc.screen_state == sts.ScreenState.REWARDS:
                inspected, _ = _drain_rewards_matching(gc, fl_obs)
                sim_rew_list.extend(inspected)
            elif gc.screen_state == sts.ScreenState.TREASURE_ROOM:
                sts.get_legal_game_actions(gc)[0].execute(gc)
            elif gc.screen_state == sts.ScreenState.REST_ROOM:
                la = sts.get_legal_game_actions(gc)
                upgraded = fl_obs.get("end_deck", Counter()) - fl_obs.get("start_deck", Counter())
                if any(up > 0 for _, up in upgraded) and len(la) > 1:
                    la[1].execute(gc)  # Smith
                else:
                    la[0].execute(gc)
            elif gc.screen_state == sts.ScreenState.CARD_SELECT:
                _apply_matching_card_select(gc, fl_obs.get("end_deck", Counter()))
            else:
                la = sts.get_legal_game_actions(gc)
                if not la:
                    break
                la[0].execute(gc)

        if fl_obs.get("encounter"):
            checks.append(ParityCheck(
                f"fl{fl:02d}.encounter",
                sim_enc == fl_obs["encounter"],
                f"real={fl_obs['encounter']} sim={sim_enc}",
            ))

        if fl_obs.get("reward_bursts"):
            real_b = fl_obs["reward_bursts"][0]
            sim_b = sim_rew_list[0] if sim_rew_list else {"gold": 0, "gold_items": [], "relics": [], "potions": [], "card_sets": []}
            # Compare rewards items offered (card sets, relics, potions, non-stolen gold).
            real_cards = fl_obs.get("card_rewards") or []
            sim_cards = sim_b["card_sets"]
            gold_items = sim_b.get("gold_items") or []
            gold_ok = (real_b["gold"] in gold_items) if real_b["stolen_gold"] else (real_b["gold"] == sim_b["gold"])
            shown_gold = real_b["gold"] if (real_b["stolen_gold"] and gold_ok) else sim_b["gold"]
            # Compare non-key relics (Sapphire Key is skipped/taken separately via KEY action).
            rel_ok = sorted(real_b["relics"]) == sorted(sim_b["relics"])
            pot_ok = sorted(real_b["potions"]) == sorted(sim_b["potions"])
            cards_ok = real_cards == sim_cards
            all_ok = gold_ok and rel_ok and pot_ok and cards_ok
            detail = (
                f"gold={shown_gold}/{real_b['gold']} "
                f"relics={sim_b['relics']}/{real_b['relics']} "
                f"pots={sim_b['potions']}/{real_b['potions']} "
                f"cards={len(sim_cards[0]) if sim_cards else 0}opt"
            )
            checks.append(ParityCheck(f"fl{fl:02d}.rewards", all_ok, detail))

    # 4. Boss Floor 16 & Boss Treasure Floor 17
    if 16 in floor_obs and gc.screen_state == sts.ScreenState.MAP_SCREEN:
        fl16 = floor_obs[16]
        sts.get_legal_game_actions(gc)[0].execute(gc)
        sim_boss_enc, _ = _fight_battle()
        checks.append(ParityCheck(
            "fl16.encounter",
            sim_boss_enc == fl16.get("encounter"),
            f"real={fl16.get('encounter')} sim={sim_boss_enc}",
        ))
        sim_rew, _ = _drain_rewards_matching(gc, fl16)
        if fl16.get("reward_bursts"):
            real_b = fl16["reward_bursts"][0]
            sim_b = sim_rew[0] if sim_rew else {"gold": 0, "relics": [], "potions": [], "card_sets": []}
            ok = (
                real_b["gold"] == sim_b["gold"]
                and sorted(real_b["potions"]) == sorted(sim_b["potions"])
                and (fl16.get("card_rewards") or []) == sim_b["card_sets"]
            )
            checks.append(ParityCheck(
                "fl16.rewards",
                ok,
                f"gold={sim_b['gold']}/{real_b['gold']} cards={fl16.get('card_rewards') == sim_b['card_sets']}",
            ))

    if 17 in floor_obs and gc.screen_state == sts.ScreenState.BOSS_RELIC_REWARDS:
        fl17 = floor_obs[17]
        la = sts.get_legal_game_actions(gc)
        sim_boss_relics = []
        calling_bell_act = None
        picked_boss_relic = None
        after_relics = set(fl17.get("end_relics", [])) - set(fl17.get("start_relics", []))

        for a in la:
            g2 = gc.clone()
            before = len(g2.relics)
            a.execute(g2)
            added = [int(r.id) for r in g2.relics[before:]]
            if added:
                sim_boss_relics.extend(added)
                if added[0] in after_relics:
                    picked_boss_relic = a
                if added[0] == int(sts.RelicId.CALLING_BELL):
                    calling_bell_act = a

        real_br = fl17.get("boss_relics") or []
        checks.append(ParityCheck(
            "fl17.boss_relics",
            sim_boss_relics == real_br,
            f"real={real_br} sim={sim_boss_relics}",
        ))

        if fl17.get("reward_bursts") and (calling_bell_act or picked_boss_relic):
            (calling_bell_act or picked_boss_relic).execute(gc)
            if gc.screen_state == sts.ScreenState.REWARDS:
                cb_rew, _ = _drain_rewards_matching(gc, fl17)
                real_cb = sorted(fl17["reward_bursts"][0]["relics"])
                sim_cb = sorted(cb_rew[0]["relics"]) if cb_rew else []
                checks.append(ParityCheck(
                    "fl17.calling_bell",
                    real_cb == sim_cb,
                    f"real={real_cb} sim={sim_cb}",
                ))

    return checks


def _slim_deck(cards: list[dict]) -> list[dict]:
    return [{"id": c.get("id") or c.get("name"), "upgrades": int(c.get("upgrades") or 0)} for c in cards]


def _slim_relics(relics: list[dict]) -> list[dict]:
    return [{"id": r.get("id") or r.get("name"), "counter": r.get("counter")} for r in relics]


def _slim_potions(potions: list[dict]) -> list[dict]:
    return [{"id": p.get("id") or p.get("name")} for p in potions]


def _compact_gs(gs: dict, include_map: bool) -> dict:
    slim = {
        "seed": gs.get("seed"),
        "class": gs.get("class"),
        "ascension_level": gs.get("ascension_level"),
        "act": gs.get("act"),
        "act_boss": gs.get("act_boss"),
        "floor": gs.get("floor"),
        "room_type": gs.get("room_type"),
        "room_phase": gs.get("room_phase"),
        "screen_type": gs.get("screen_type"),
        "current_hp": gs.get("current_hp"),
        "max_hp": gs.get("max_hp"),
        "gold": gs.get("gold"),
        "deck": _slim_deck(gs.get("deck") or []),
        "relics": _slim_relics(gs.get("relics") or []),
        "potions": _slim_potions(gs.get("potions") or []),
    }
    if include_map and gs.get("map"):
        slim["map"] = gs["map"]
    ss = gs.get("screen_state")
    if ss and gs.get("screen_type") != "NONE":
        slim["screen_state"] = ss
    cs = gs.get("combat_state")
    if isinstance(cs, dict) and cs.get("monsters"):
        slim["combat_state"] = {
            "monsters": [{"id": mo.get("id"), "intent": mo.get("intent")} for mo in cs["monsters"]]
        }
    return slim


def trim_ooc_recording(messages: list[dict], out_path: Path) -> int:
    """Write a minimal JSONL fixture keeping only out-of-combat states + 1st combat monsters per floor."""
    runs = extract_act1_runs(messages)
    ironclad_runs = [r for r in runs if _norm(r[0].get("class", "")) == "ironclad"]
    if not ironclad_runs:
        raise ValueError("No Floor-0 Ironclad run found in recording")
    target_run = max(ironclad_runs, key=len)
    target_seed = target_run[0]["seed"]

    target_msgs = [
        (idx, msg["game_state"])
        for idx, msg in enumerate(messages)
        if isinstance(msg, dict)
        and isinstance(msg.get("game_state"), dict)
        and msg["game_state"].get("seed") == target_seed
        and (int(msg["game_state"].get("act") or 0) == 1 or (int(msg["game_state"].get("act") or 0) == 2 and int(msg["game_state"].get("floor") or 0) == 17))
    ]
    first_idx_for_floor: dict[int, int] = {}
    last_idx_for_floor: dict[int, int] = {}
    for pos, (_, gs) in enumerate(target_msgs):
        fl = int(gs.get("floor") or 0)
        first_idx_for_floor.setdefault(fl, pos)
        last_idx_for_floor[fl] = pos
    boundary_positions = set(first_idx_for_floor.values()) | set(last_idx_for_floor.values())

    kept: list[dict] = []
    seen_map = False
    seen_combat_floors: set[tuple[int, int]] = set()
    seen_screen_sigs: set[tuple] = set()

    for pos, (_, gs) in enumerate(target_msgs):
        act = int(gs.get("act") or 0)
        fl = int(gs.get("floor") or 0)
        include_map = (not seen_map) and act == 1 and bool(gs.get("map"))
        if include_map:
            seen_map = True

        st = gs.get("screen_type")
        cs = gs.get("combat_state")
        keep = include_map or (pos in boundary_positions)

        if isinstance(cs, dict) and st == "NONE":
            monsters = cs.get("monsters") or []
            if monsters and all(m.get("intent") != "DEBUG" for m in monsters):
                key = (act, fl)
                if key not in seen_combat_floors:
                    seen_combat_floors.add(key)
                    keep = True
        elif st in ("EVENT", "CARD_REWARD", "COMBAT_REWARD", "BOSS_REWARD", "SHOP_SCREEN", "MAP") and not (
            st == "CARD_REWARD" and gs.get("room_phase") == "COMBAT"
        ):
            sig = (act, fl, st, json.dumps(gs.get("screen_state") or {}, sort_keys=True))
            if sig not in seen_screen_sigs:
                seen_screen_sigs.add(sig)
                keep = True

        if keep:
            kept.append({"message": {"game_state": _compact_gs(gs, include_map)}})

    out_path.parent.mkdir(parents=True, exist_ok=True)
    with open(out_path, "w", encoding="utf-8") as handle:
        for rec in kept:
            handle.write(json.dumps(rec) + "\n")
    return len(kept)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("recording")
    parser.add_argument("--trim-out", type=Path, default=None, help="Optionally export a compact OOC fixture JSONL")
    parser.add_argument("--allow", nargs="*", default=[], help="Check names allowed to differ")
    args = parser.parse_args(argv)

    messages = load(args.recording)
    if args.trim_out is not None:
        count = trim_ooc_recording(messages, args.trim_out)
        print(f"Wrote {count} trimmed frames to {args.trim_out}")
        messages = load(str(args.trim_out))

    checks = check_act1_seed_parity(messages)
    allowed = set(args.allow)
    for chk in checks:
        print(chk.format_line())

    n_ok = sum(c.ok for c in checks)
    n_diff = sum(not c.ok for c in checks)
    unexpected = [c for c in checks if not c.ok and c.name not in allowed]
    print(f"\n{len(checks)} checks: {n_ok} match, {n_diff} differ")
    return 0 if not unexpected else 1


if __name__ == "__main__":
    raise SystemExit(main())
