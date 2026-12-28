# Fidelity: checking the simulator against the real game

A replay test for this simulator. It takes recordings of real Slay the Spire combat (captured
through CommunicationMod), rebuilds each state in the simulator, tries every legal action, and
reports any real transition the simulator cannot reproduce exactly.

- `spire_replay/snapshot.py` — real-game JSON → simulator snapshot (vendored from
  `Jialeiv/sts-rl-agent`, MIT; local changes marked `LOCAL:`).
- `spire_replay/compare.py` — the comparison. No action log is needed, so recordings of ordinary
  hand-played games work.
- `spire_replay/replay.py` — command line: replay a recording and print differences.
- `spire_replay/seed_parity.py` — Stage 0a out-of-combat seed-parity checker (map, boss, Neow, encounters, events, rewards, chests, shops, boss relics) + compact fixture trimmer.
- `spire_replay/recorder.py` — CommunicationMod process that records a game you play by hand.
- `spire_replay/trim.py` — shrink a raw recording into a small fixture.
- `spire_replay/synth.py` — simulator-generated recordings, used to self-test the harness.
- `mod/` — Steam State Export mod: adds the game's exact RNG state to its combat JSON, so shuffles
  and monster move rolls are checked too (from `Jialeiv/sts-rl-agent`, MIT).
- `recordings/` — `fixture_*` are trimmed real recordings used by the tests; raw `real_*` files
  are gitignored.

## Run

Build the `slaythespire` module first (see the top-level README), then from this folder:

```bash
python -m pytest tests -q
python -m spire_replay.replay recordings/fixture_slavers_exact_rng.jsonl --all
python -m spire_replay.seed_parity recordings/fixture_act1_a0_seed_parity.jsonl --allow fl11.event
```

## Record a real game (macOS, Steam Workshop mods)

1. Build and install the RNG mod (needs a JDK), then tick "Steam State Export" in ModTheSpire:
   `STS_INSTALL_MOD=1 mod/build.sh`
2. In `~/Library/Preferences/ModTheSpire/CommunicationMod/config.properties` set
   `command=<python> <abs path>/fidelity/spire_replay/recorder.py`
3. Restart the game and play Ironclad normally. A file appears in `recordings/`.
4. `python -m spire_replay.replay recordings/real_<timestamp>.jsonl`

## Reading a difference

`ok` means some legal simulator action (or short sequence, if the recording skipped states)
reproduces the real next state exactly. A `DIFF` is one of:

1. **Harness gap** — the game's JSON cannot fully describe a simulator state (hidden monster
   counters, internal flags, states captured mid-animation). Fix here.
2. **Simulator rule bug** — confirm against the game's own code before fixing, e.g.
   `javap -c -p -cp <game>/desktop-1.0.jar com.megacrit.cardcrawl.monsters.exordium.SlaverRed`.
3. **Unexplained** — list it below.

## Results (Nov 2026, A20 & A0 Ironclad)

| Fixture / Recording | Scope | Match | RNG checked |
| --- | --- | --- | --- |
| `fixture_act1_a20_ironclad` | A20 Act 1 combat | 71 / 71 | no |
| `fixture_act2_floors18_19` | A20 Act 2 combat | 19 / 19 | no |
| `fixture_slavers_exact_rng` | A20 Slavers combat | 19 / 21 | yes |
| `real_20261123_194053` | A0 Act 1 combat | 151 / 153 | yes |
| `fixture_act1_a0_seed_parity` | A0 Act 1 out-of-combat seed parity | 30 / 31 checks | seed exact |

Simulator bugs found and fixed (verified against `desktop-1.0.jar` bytecode with `javap`):
- Red Slaver move selection (`Entangle` never recorded as used; `Stab` threshold 50 instead of 55; `Scrape` allowed twice in a row at A17+).
- Hexaghost `ACTIVATE` turn (`MonsterSpecific.cpp`): removed spurious `bc.noOpRollMove()`, which shifted `aiRng` by +1 on Turn 1.
- Large Slime split (`Monster::largeSlimeSplit`): removed duplicate `extraRollMoveOnTurn` mark on top of `bc.noOpRollMove()`, which shifted `aiRng` by +1 on split.

Harness fixes:
- `snapshot.py`: mapped Gremlin Nob's Power ID `"Anger"` to `"ENRAGE"` instead of `"ANGRY"`.
- `compare.py` + bindings: preserve hidden `unique_power_0` (Hexaghost's `orbActiveCount` cycle counter) across turns.

Resolved `Skill Potion` / `Attack Potion` `card_random` RNG difference:
- Confirmed via `javap com.megacrit.cardcrawl.actions.unique.DiscoveryAction` that `update()` calls `generateCardChoices()` on **every render frame** before checking `duration == Settings.ACTION_DUR_FAST`, spinning vanilla `cardRandomRng` repeatedly (`counter` 3 → 37 → 49) while waiting for card selection rather than rolling 3 choices once.

Out-of-combat seed parity (Stage 0a):
- Verified 100% seed match on A0 Act 1 boss (`Hexaghost`), all `60 / 60` map nodes, Neow (`Juzu Bracelet`), all `11 / 11` monster/elite/event/boss encounters, all `11 / 11` card reward screens (`37` cards, including `Question Card`), gold, potions, chest, relics, all `3` boss relics, and all `3` `Calling Bell` relics.
- Known intentional divergence (`fl11.event`): `GameContext.h` sets `disableMatchAndKeep = true`, removing `MATCH_AND_KEEP` from `getShrine()` (shrinking the A0 Act 1 pool from 13 to 12); on this seed `eventRng.random(12) == 10` picks `NoteForYourself` in the real game vs `eventRng.random(11) == 11` picking `The Woman in Blue` in the simulator.
- Shop parity is implemented in `seed_parity.py` (`SHOP_SCREEN`) and awaits a recording that enters a Shop.

## Known harness gaps

Self-test: 2,411 of 2,434 simulator-generated steps replay exactly. The rest:

- Panache's cards-remaining counter and the Guardian's Mode Shift growth are not restored.
- Hidden monster state is carried forward from the previous matched step (`misc_info`, `unique_power_0`), so a recording that starts mid-fight can mis-predict a monster's next move.
- A cost changed for this turn only restores as changed for the whole combat.
- Ironclad only: no orbs or stances.
