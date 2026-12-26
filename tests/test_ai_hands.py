"""The hand on each turn for the AI Coach (ai_hands.py), and its place in the
game review's prompt. Streams are small and hand-written; whole games come from
the anonymized replay fixtures."""

import pytest

from mtga_tracker import ai_hands, ai_prompts
from tests.ai_game_fixtures import load_replay_fixture

ME, OPP = 2, 1
LANDS = {"Swamp"}
#: One recorded game: the kept seven, then per turn (active seat, drawn in the
#: beginning phase, [(phase, card, from, to)]).
KEPT = ["Case", "Swamp", "Downfall", "Swamp", "Rat", "Swamp", "Swamp"]
GAME = [
    (OPP, None, []),
    (
        ME,
        "Skeleton",
        [("Main1", "Swamp", "hand", "battlefield"), ("Main1", "Rat", "hand", "stack")],
    ),
    (OPP, None, []),
    (ME, "Khan", [("Main1", "Swamp", "hand", "battlefield"), ("Main1", "Case", "hand", "stack")]),
    (OPP, None, []),
    (
        ME,
        "Boots",
        [("Main1", "Swamp", "hand", "battlefield"), ("Main1", "Skeleton", "hand", "stack")],
    ),
    (OPP, None, []),
    (
        ME,
        "Swamp",
        [
            ("Main1", "Swamp", "hand", "battlefield"),
            ("Main1", "Khan", "hand", "stack"),
            ("Main1", "Swamp", "library", "hand"),
            ("Main1", "Georgiou", "library", "hand"),
        ],
    ),
    (OPP, None, [("Combat", "Downfall", "hand", "stack")]),
]


def _stream(game=GAME, kept=KEPT):
    """A replay stream of ``game``: a card is one object from its first move on."""
    names = sorted({*kept, *(c for _s, d, m in game for c in [d, *(x[1] for x in m)] if c)})
    held, events, count = {}, [], 0

    def move(turn, phase, card, source, to):
        nonlocal count
        if source == "hand":
            obj = held[card].pop(0)
        else:
            count += 1
            obj = str(count)
        if to == "hand":
            held.setdefault(card, []).append(obj)
        events.append(
            {
                "kind": "move",
                "turn": turn,
                "phase": phase,
                "obj": obj,
                "card": card,
                "from": source,
                "to": to,
                "owner": ME,
                "controller": ME,
                "inferred": False,
            }
        )

    for card in kept:
        move(0, None, card, "library", "hand")
    for number, (_seat, drawn, moves) in enumerate(game, start=1):
        events.append({"kind": "turn", "turn": number, "phase": "Phase_Beginning"})
        if drawn:
            move(number, "Phase_Beginning", drawn, "library", "hand")
        events.append({"kind": "phase", "turn": number, "phase": "Phase_Main1"})
        for phase, card, source, to in moves:
            move(number, f"Phase_{phase}", card, source, to)
    cards = {n: {"name": n, "primary_type": "Land" if n in LANDS else "Creature"} for n in names}
    return {"player_seat": ME, "cards": cards, "events": events}


def test_the_hand_is_the_one_after_the_draw_and_before_the_first_play():
    hands = ai_hands.hands_from_stream(_stream())
    assert ai_hands.hand_text(hands.by_turn[1]) == (
        "(7): Case; Downfall; Rat; Swamp x4. Lands in play: 0"
    )
    assert ai_hands.hand_text(hands.by_turn[2]) == (
        "(8): Case; Downfall; Rat; Skeleton; Swamp x4. Lands in play: 0"
    )
    assert ai_hands.hand_text(hands.by_turn[8]) == (
        "(5): Boots; Downfall; Khan; Swamp x2. Lands in play: 3"
    )
    # What turn 8 drew after the hand was read shows on the next turn.
    assert "Georgiou" in hands.by_turn[9].cards
    assert ai_hands.hand_text(hands.final) == ("(4): Boots; Georgiou; Swamp x2. Lands in play: 4")


def test_a_turn_that_ends_before_its_main_phase_keeps_its_last_state():
    stream = _stream()
    stream["events"] += [
        {"kind": "turn", "turn": 10, "phase": "Phase_Beginning"},
        {
            "kind": "move",
            "turn": 10,
            "phase": "Phase_Beginning",
            "obj": "99",
            "card": "Rat",
            "from": "library",
            "to": "hand",
            "owner": ME,
            "controller": ME,
        },
    ]
    hands = ai_hands.hands_from_stream(stream)
    assert hands.by_turn[10] == hands.final
    assert "Rat" in hands.final.cards


def test_a_mulligan_card_put_on_the_bottom_is_not_in_the_first_hand():
    stream = _stream()
    first_turn = next(i for i, e in enumerate(stream["events"]) if e["kind"] == "turn")
    bottomed = dict(
        stream["events"][0], turn=1, phase="Phase_Beginning", **{"from": "hand", "to": "library"}
    )
    stream["events"].insert(first_turn + 1, bottomed)
    # The Case went to the bottom, so the cast on turn 4 is another copy's.
    stream["events"] = [e for e in stream["events"] if e.get("turn", 0) < 4]
    hands = ai_hands.hands_from_stream(stream)
    assert "Case" not in hands.by_turn[1].cards
    assert len(hands.by_turn[1].cards) == 6


def test_a_land_fetched_onto_the_battlefield_is_never_in_the_hand():
    """The game's drawn list counts a land a card put straight into play."""
    game = GAME[:3] + [(ME, "Khan", [("Main1", "Swamp", "library", "battlefield")])]
    drawn = [
        {"display_name": "Skeleton (Creature 2/2)", "type_category": "Creature"},
        {"display_name": "Khan (Creature 3/3)", "type_category": "Creature"},
        {"display_name": "Swamp (Land)", "type_category": "Land"},
    ]
    hands = ai_hands.hands_from_stream(_stream(game), drawn)
    assert hands.final.cards.count("Swamp") == 3
    assert hands.final.lands == 2


def test_the_opponents_cards_are_left_out():
    stream = _stream()
    stream["events"].append(
        {
            "kind": "move",
            "turn": 9,
            "phase": "Phase_Main1",
            "obj": "500",
            "card": "Rat",
            "from": "library",
            "to": "hand",
            "owner": OPP,
            "controller": OPP,
        }
    )
    assert "Rat" not in ai_hands.hands_from_stream(stream).final.cards


def test_a_card_learned_later_is_named_and_a_known_one_keeps_its_name():
    stream = _stream()
    unknown = dict(stream["events"][0], obj="77", card=None)
    stream["events"].insert(1, unknown)
    assert ai_hands.UNKNOWN in ai_hands.hands_from_stream(stream).final.cards
    stream["events"].append({"kind": "identity", "turn": 9, "obj": "77", "card": "Rat"})
    boots = next(e["obj"] for e in stream["events"] if e.get("card") == "Boots")
    stream["events"].append({"kind": "identity", "turn": 9, "obj": boots, "card": "Khan"})
    final = ai_hands.hands_from_stream(stream).final
    assert sorted(final.cards) == ["Boots", "Georgiou", "Rat", "Swamp", "Swamp"]


@pytest.mark.parametrize(
    "gap", ["left untracked", "inferred", "missing draw", "no hand", "no seat"]
)
def test_a_record_with_a_gap_gives_no_hands(gap):
    stream, drawn = _stream(), []
    if gap == "left untracked":
        del stream["events"][0]  # the Case is cast on turn 4 all the same
    elif gap == "inferred":
        stream["events"][0]["inferred"] = True
    elif gap == "missing draw":
        drawn = [{"display_name": "Wurm (Creature 6/6)", "type_category": "Creature"}]
    elif gap == "no hand":
        stream["events"] = [e for e in stream["events"] if e["kind"] != "move"]
    else:
        stream["player_seat"] = None
    assert ai_hands.hands_from_stream(stream, drawn) is None


def test_an_unreadable_replay_gives_no_hands(tmp_path):
    assert ai_hands.hands_for_game(tmp_path / "missing.sqlite3", "g") is None


def _prompt(db_path, game_id, level=None, budget=16000):
    return ai_prompts.build_game_prompt(
        db_path,
        game_id,
        None,
        budget_tokens=budget,
        chars_per_token=3.8,
        max_tokens=1000,
        level=level,
    )


@pytest.fixture
def game(tmp_path):
    db_path = tmp_path / "t.sqlite3"
    return db_path, load_replay_fixture(db_path, "short_game", recorded=False)


def test_the_prompt_gives_the_hand_on_each_turn(game):
    user = _prompt(*game).user
    assert user.count(ai_hands.NOTE) == 1
    assert (
        "T4 You (life after: you 20, opp 19)\n"
        "  Your hand (7): Fecund Greenshell; Forest x2; Meltstrider's Resolve; "
        "Sapling Nursery x2; Simulacrum Shaper. Lands in play: 1\n"
        "  You: drew [Sapling Nursery]\n"
    ) in user
    assert "\nYour hand at the end (" in user
    # Every turn has one, the opponent's too.
    assert user.count("\n  Your hand (") == 11


def test_the_hands_are_cut_with_the_rest(game):
    prompts = [_prompt(*game, level=level) for level in range(ai_prompts.MAX_CUT_LEVEL + 1)]
    lengths = [len(prompt.user) for prompt in prompts]
    assert lengths == sorted(lengths, reverse=True)
    assert "T3 Opp (life after: you 20, opp 20)\n  Your hand (6)" in prompts[1].user
    assert "T3 Opp (life after: you 20, opp 20)\n  Your hand" not in prompts[2].user
    assert "T4 You (life after: you 20, opp 19)\n  Your hand (7)" in prompts[5].user
    assert "Your hand" not in prompts[6].user
    assert "hand" not in prompts[1].cut_text
    assert "your hand on your own turns only" in prompts[2].cut_text
    assert prompts[6].cut_text.endswith("no draws by turn; no hands by turn")


def test_without_hands_the_prompt_is_as_before(game, monkeypatch):
    monkeypatch.setattr(ai_hands, "hands_for_game", lambda *args: None)
    for level in range(ai_prompts.MAX_CUT_LEVEL + 1):
        prompt = _prompt(*game, level=level)
        assert "Your hand" not in prompt.user
        assert "hand" not in (prompt.cut_text or "")
