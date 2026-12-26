/**
 * The player's hand on each turn, for the AI Coach's game review. The hands
 * come from the replay viewer's own board state (replay/reducer.ts), so the
 * AI is told about the same cards the replay shows.
 */
import { fetchReplay } from '../api';
import { buildTimeline, stateAt } from '../replay/reducer';
import type { BoardState, ReplayTimeline } from '../replay/reducer';
import type { ReplayStream } from '../replay/types';

/** Card names in the hand (null: not known) and the lands on the player's battlefield. */
export interface HeldCards {
  cards: (string | null)[];
  lands: number;
}

/** What `POST /api/ai-review/...` takes as `hands` (ai_hands.py). */
export interface GameHands {
  turns: (HeldCards & { turn: number })[];
  end: HeldCards;
}

function held(state: BoardState): HeldCards {
  const { hand, battlefield } = state.seats[state.playerSeat].zones;
  const cardOf = (obj: string) => {
    // The card an object first showed is what it is (computeHindsight).
    const key = state.hindsight.get(obj) ?? state.objects.get(obj)?.card;
    return key ? state.cards[key] : undefined;
  };
  return {
    cards: hand.map((obj) => cardOf(obj)?.name ?? null),
    lands: battlefield.filter((obj) => cardOf(obj)?.primary_type === 'Land').length,
  };
}

/**
 * The record follows every card of the player's hand: none was only counted,
 * guessed into it, or left it without having been in it. A wrong hand is worse
 * than none, so a game that fails this is reviewed without hands.
 */
function handIsFollowed(timeline: ReplayTimeline): boolean {
  const { stream, events, final } = timeline;
  const me = stream.player_seat;
  let movedAfterStart = false;
  for (const event of events) {
    if (event.kind !== 'move' || event.owner !== me) continue;
    if (event.to === 'hand' && event.inferred) return false;
    if (event.from === 'hand') {
      const before = stateAt(timeline, event.seq - 1);
      // A mulligan's bottomed card is in the library already when its own move comes.
      const bottomed = event.to === 'library' && before.objects.get(event.obj)?.zone === 'library';
      if (!bottomed && !before.seats[me].zones.hand.includes(event.obj)) return false;
    }
    if (event.turn > 0 && (event.from === 'hand' || event.to === 'hand')) movedAfterStart = true;
  }
  return movedAfterStart && final.seats[me].hiddenHand === 0;
}

/**
 * The hand as each turn's main phase began (after the draw), or as the turn
 * ended when it never got there; null when the record has a gap.
 */
export function handsByTurn(stream: ReplayStream): GameHands | null {
  const timeline = buildTimeline(stream);
  if (!timeline.final.seats[stream.player_seat] || !handIsFollowed(timeline)) return null;
  const turns = stream.turns.map(({ turn, first_seq, last_seq }) => {
    const main = stream.events.find(
      (event) =>
        event.seq > first_seq && event.seq <= last_seq && event.phase !== null && event.phase !== 'Phase_Beginning',
    );
    return { turn, ...held(stateAt(timeline, main ? main.seq - 1 : last_seq)) };
  });
  return { turns, end: held(timeline.final) };
}

/** Far past any real game: a longer list could push the request over the route's 64 KB. */
const MAX_LENGTH = 40_000;

let last: { gameId: string; hands: Promise<GameHands | null> } | null = null;

/** A game's hands from its replay; null when there is none to read (the review goes without). */
export function fetchGameHands(gameId: string): Promise<GameHands | null> {
  if (last?.gameId === gameId) return last.hands;
  const hands = fetchReplay(gameId)
    .then((stream) => {
      const found = handsByTurn(stream);
      return found && JSON.stringify(found).length <= MAX_LENGTH ? found : null;
    })
    .catch(() => {
      // Not kept: the next request tries again.
      if (last?.hands === hands) last = null;
      return null;
    });
  last = { gameId, hands };
  return hands;
}
