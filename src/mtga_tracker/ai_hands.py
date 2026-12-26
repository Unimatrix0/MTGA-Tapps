"""The player's hand on each turn, in the AI Coach's game review.

The game page works the hands out with the replay viewer's own board state
(``ui/src/ai/gameHands.ts``) and sends them with the request, so there is one
piece of code that follows a hand. This module checks what the page sent and
writes it into the prompt. Without hands (the replay has a gap, or the player
picked that in Settings → AI, ``ai_settings``'s ``game_review_hands``) the
prompt tells the AI to work the hand out itself.
"""

import re
from collections import Counter
from dataclasses import dataclass
from typing import AbstractSet, Any, Dict, List, Optional, Tuple

UNKNOWN = "unknown card"

#: The line under the LOG header that says what the hand lines are.
NOTE = (
    '"Your hand" is what you held when the turn\'s main phase began (after the draw), worked '
    "out by the tracker from every recorded card move. Only suggest holding or playing a card "
    "you held at that point or drew later that turn.\n"
)

#: The same line when no hands are sent: the kept hand, the draws and the log
#: give them.
TRACK_NOTE = (
    "Your hand is not listed turn by turn. Before you judge a play, work out what you held: "
    "start from the kept hand (less any cards put on the bottom), add each card drawn or "
    "returned to hand, and take away each card played, cast, discarded or otherwise moved out "
    "of it. A land in the draws may have been put straight onto the battlefield by a card; the "
    "log says so. Only suggest holding or playing a card you held at that point. If you can't "
    "tell whether you held it, say so.\n"
)

#: Past this cut level only the player's own turns carry a hand.
BOTH_TURNS_LEVEL = 1
#: From this cut level on no hand is sent, nor the draws to work it out from.
NO_HANDS_LEVEL = 6

MAX_TURNS = 500
MAX_CARDS = 250
MAX_NAME = 200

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

    def named(self, known: AbstractSet[str]) -> "Hands":
        """The same hands with only the game's own card names in them: any other
        text the page sent reads "unknown card" and never reaches the prompt."""

        def name(card: str) -> str:
            plain = _SUFFIX.sub("", card)
            return next((n for n in (plain, plain.split(" // ")[0]) if n in known), UNKNOWN)

        def checked(hand: TurnHand) -> TurnHand:
            return TurnHand(tuple(name(card) for card in hand.cards), hand.lands)

        return Hands({turn: checked(h) for turn, h in self.by_turn.items()}, checked(self.final))


def _count(value: Any, most: int) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or not 0 <= value <= most:
        raise ValueError("The hands sent with this game can't be read.")
    return value


def _hand(value: Any) -> TurnHand:
    cards = value.get("cards") if isinstance(value, dict) else None
    if not isinstance(cards, list) or len(cards) > MAX_CARDS:
        raise ValueError("The hands sent with this game can't be read.")
    for card in cards:
        if card is not None and (not isinstance(card, str) or len(card) > MAX_NAME):
            raise ValueError("The hands sent with this game can't be read.")
    return TurnHand(tuple(card or UNKNOWN for card in cards), _count(value.get("lands"), 1000))


def clean_hands(value: Any) -> Optional[Hands]:
    """The ``hands`` of a request (``{turns: [{turn, cards, lands}], end: {cards,
    lands}}``), None when the page sent none; ValueError when it is not that."""
    if value is None:
        return None
    turns = value.get("turns") if isinstance(value, dict) else None
    if not isinstance(turns, list) or len(turns) > MAX_TURNS:
        raise ValueError("The hands sent with this game can't be read.")
    by_turn: Dict[int, TurnHand] = {}
    for turn in turns:
        hand = _hand(turn)
        by_turn[_count(turn.get("turn"), 10_000)] = hand
    return Hands(by_turn, _hand(value.get("end")))


def hand_text(hand: TurnHand) -> str:
    """ "(3): Khan, Vengeful Heart; Swamp x2. Lands in play: 3"."""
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


def log_note(hands: Optional[Hands], level: int) -> str:
    """The line under the LOG header at a cut level."""
    if level >= NO_HANDS_LEVEL:
        return ""
    return TRACK_NOTE if hands is None else NOTE


def cut_piece(hands: Optional[Hands], level: int) -> Optional[str]:
    """What a cut level leaves out of the hands, for the cut's description."""
    if hands is None or level <= BOTH_TURNS_LEVEL:
        return None
    return "no hands by turn" if level >= NO_HANDS_LEVEL else "your hand on your own turns only"


__all__: List[str] = [
    "Hands",
    "NOTE",
    "TRACK_NOTE",
    "TurnHand",
    "UNKNOWN",
    "clean_hands",
    "cut_piece",
    "hand_text",
    "log_note",
    "turn_line",
]
