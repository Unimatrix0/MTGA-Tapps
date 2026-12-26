"""The player's hand on each turn, for the AI Coach's game review.

The replay data records every card that moves. Following the player's cards
into and out of the hand gives the hand at any point, the same way the replay
viewer draws it. A wrong hand is worse than none, so a record with a gap gives
no hands at all and the prompt goes without them.
"""

import re
import sqlite3
from collections import Counter, OrderedDict
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple

UNKNOWN = "unknown card"

#: The line under the LOG header that says what the hand lines are.
NOTE = (
    '"Your hand" is what you held when the turn\'s main phase began (after the draw), worked '
    "out by the tracker from every recorded card move. Only suggest holding or playing a card "
    "you held at that point or drew later that turn.\n"
)

#: Past this cut level only the player's own turns carry a hand.
BOTH_TURNS_LEVEL = 1
#: From this cut level on no hand is sent.
NO_HANDS_LEVEL = 6

_SUFFIX = re.compile(r"\s+\([^()]*\)$")


@dataclass(frozen=True)
class TurnHand:
    """The hand (card names) and the lands the player controls at one point."""

    cards: Tuple[str, ...]
    lands: int


@dataclass(frozen=True)
class Hands:
    by_turn: Dict[int, TurnHand]
    final: TurnHand


def hands_from_stream(
    stream: Dict[str, Any], drawn: Iterable[Dict[str, Any]] = ()
) -> Optional[Hands]:
    """The hands of a replay stream (docs/REPLAY_FORMAT.md), or None when the
    record has a gap. ``drawn`` is ``game_detail``'s list of drawn cards: a
    spell in it that the stream never moves out of the library or into the hand
    is such a gap. Lands are not checked: the list also holds lands a card put
    straight onto the battlefield, which were never in the hand."""
    seat = stream.get("player_seat")
    cards = stream.get("cards") or {}
    if seat is None:
        return None
    hand: "OrderedDict[Any, Optional[str]]" = OrderedDict()
    lands: set = set()
    arrived: "Counter[str]" = Counter()
    by_turn: Dict[int, TurnHand] = {}
    settled = False
    had_hand = False

    def name(card: Any) -> str:
        found = (cards.get(card) or {}).get("name") if card is not None else None
        return _SUFFIX.sub("", str(found)) if found else UNKNOWN

    def now() -> TurnHand:
        return TurnHand(tuple(name(card) for card in hand.values()), len(lands))

    turn = 0
    for event in stream.get("events") or []:
        kind = event.get("kind")
        number = int(event.get("turn") or 0)
        if kind == "turn":
            # A turn that never reached its main phase keeps its last state.
            if turn > 0 and not settled:
                by_turn[turn] = now()
            turn, settled = number, False
        elif turn > 0 and not settled and event.get("phase") not in (None, "Phase_Beginning"):
            by_turn[turn] = now()
            settled = True
        if kind == "identity":
            # Only a card not known yet: a later name for a known one is not trusted.
            if event.get("obj") in hand and hand[event["obj"]] is None:
                hand[event["obj"]] = event.get("card")
        if kind != "move":
            continue
        obj, card = event.get("obj"), event.get("card")
        if event.get("owner") == seat:
            if event.get("from") == "library" or event.get("to") == "hand":
                arrived[name(card)] += 1
            if event.get("from") == "hand":
                if obj not in hand:
                    return None
                del hand[obj]
            if event.get("to") == "hand":
                if event.get("inferred"):
                    return None
                hand[obj] = card
                had_hand = True
        land = (cards.get(card) or {}).get("primary_type") == "Land" if card is not None else False
        if event.get("to") == "battlefield" and event.get("controller") == seat and land:
            lands.add(obj)
        elif event.get("to") == "battlefield" or event.get("from") == "battlefield":
            lands.discard(obj)
    if not had_hand or not turn:
        return None
    if not settled:
        by_turn[turn] = now()
    spells = Counter(
        _SUFFIX.sub("", str(row.get("display_name")))
        for row in drawn
        if row.get("type_category") != "Land"
        and not str(row.get("display_name")).endswith("(Land)")
    )
    if spells - arrived:
        return None
    return Hands(by_turn, now())


def hands_for_game(
    db_path: Path, game_id: str, drawn: Iterable[Dict[str, Any]] = ()
) -> Optional[Hands]:
    """One game's hands from its replay data (read-only), or None. A game
    whose replay can't be read is reviewed without them, never refused."""
    from .replay_builder import build_stream, load_replay_rows

    try:
        uri = Path(db_path).expanduser().resolve().as_uri() + "?mode=ro"
        conn = sqlite3.connect(uri, uri=True)
        try:
            rows = load_replay_rows(conn, game_id)
        finally:
            conn.close()
        return hands_from_stream(build_stream(rows), drawn) if rows else None
    except Exception:  # noqa: BLE001 - the hands are an extra, not a requirement
        return None


def hand_text(hand: TurnHand) -> str:
    """ "Khan, Vengeful Heart; Swamp x2. Lands in play: 3"."""
    counts = Counter(hand.cards)
    names = [f"{card} x{n}" if n > 1 else card for card, n in sorted(counts.items())]
    return f"({len(hand.cards)}): {'; '.join(names) or 'empty'}. Lands in play: {hand.lands}"


def turn_line(hands: Optional[Hands], number: int, *, own: bool, level: int) -> Optional[str]:
    """The line under a turn's header, or None where this cut level has none."""
    if hands is None or level >= NO_HANDS_LEVEL or number not in hands.by_turn:
        return None
    if level > BOTH_TURNS_LEVEL and not own:
        return None
    return f"Your hand {hand_text(hands.by_turn[number])}"


def cut_piece(hands: Optional[Hands], level: int) -> Optional[str]:
    """What a cut level leaves out of the hands, for the cut's description."""
    if hands is None or level <= BOTH_TURNS_LEVEL:
        return None
    return "no hands by turn" if level >= NO_HANDS_LEVEL else "your hand on your own turns only"


__all__: List[str] = [
    "Hands",
    "NOTE",
    "TurnHand",
    "cut_piece",
    "hand_text",
    "hands_for_game",
    "hands_from_stream",
    "turn_line",
]
