"""Stage 0a out-of-combat seed-parity regression test against real-game fixtures."""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from spire_replay.replay import load  # noqa: E402
from spire_replay.seed_parity import check_act1_seed_parity  # noqa: E402

# GameContext.h sets disableMatchAndKeep = true, so getShrine() excludes MATCH_AND_KEEP and
# shrinks the A0 Act 1 shrine/one-time pool from 13 to 12. On this seed eventRng.random(12) = 10
# selects NoteForYourself in the real game, whereas eventRng.random(11) = 11 selects The Woman in Blue.
KNOWN_DIFFS = {"fl11.event"}


def test_act1_a0_seed_parity():
    messages = load(ROOT / "recordings" / "fixture_act1_a0_seed_parity.jsonl")
    checks = check_act1_seed_parity(messages)
    assert len(checks) == 31

    failing = {chk.name: chk for chk in checks if not chk.ok}
    unexpected = [chk.format_line() for name, chk in failing.items() if name not in KNOWN_DIFFS]
    assert not unexpected, "\n".join(unexpected)
    assert set(failing) == KNOWN_DIFFS
