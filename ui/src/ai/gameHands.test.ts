import { afterEach, describe, expect, it, vi } from 'vitest';
import { makeSampleStream } from '../replay/fixtures/sampleStream';
import { StreamBuilder, card } from '../replay/fixtures/streamBuilder';
import { buildTimeline } from '../replay/reducer';
import type { ReplayStream } from '../replay/types';
import { fetchGameHands, handsByTurn } from './gameHands';

const ME = 1;
const OPP = 2;
const CARDS = {
  swamp: card('Swamp', 'Land'),
  rat: card('Engine Rat', 'Creature'),
  khan: card('Khan, Vengeful Heart', 'Creature'),
  robot: card('Solemn Simulacrum', 'Artifact'),
};

/** Kept two Swamps and a Rat; draws Khan on turn 2, then plays a Swamp and the Rat. */
function game(more?: (b: StreamBuilder) => void): ReplayStream {
  const b = new StreamBuilder();
  b.add('game_start', { seats_hand_sizes: { 1: 3, 2: 0 }, library_sizes: { 1: 57, 2: 60 } });
  b.move('1', 'swamp', 'library', 'hand', ME, 'draw');
  b.move('2', 'swamp', 'library', 'hand', ME, 'draw');
  b.move('3', 'rat', 'library', 'hand', ME, 'draw');
  b.turnStart(1, OPP).phaseTo('Phase_Main1');
  b.turnStart(2, ME).move('4', 'khan', 'library', 'hand', ME, 'draw');
  b.phaseTo('Phase_Main1');
  b.move('1', 'swamp', 'hand', 'battlefield', ME, 'play_land');
  b.cast('3', 'rat', ME, 's1').resolve('3', 'rat', ME, 's1', 'battlefield');
  more?.(b);
  return b.build(CARDS, { playerSeat: ME, firstSeat: OPP });
}

afterEach(() => vi.unstubAllGlobals());

describe('handsByTurn', () => {
  it('gives the hand after the draw and before the first play, and the one at the end', () => {
    expect(handsByTurn(game())).toEqual({
      turns: [
        { turn: 1, cards: ['Swamp', 'Swamp', 'Engine Rat'], lands: 0 },
        { turn: 2, cards: ['Swamp', 'Swamp', 'Engine Rat', 'Khan, Vengeful Heart'], lands: 0 },
      ],
      end: { cards: ['Swamp', 'Khan, Vengeful Heart'], lands: 1 },
    });
  });

  it("is the replay viewer's hand", () => {
    const stream = makeSampleStream();
    const { final } = buildTimeline(stream);
    const names = final.seats[stream.player_seat].zones.hand.map((obj) => stream.cards[final.objects.get(obj)!.card!].name);
    expect(names.length).toBeGreaterThan(0);
    expect(handsByTurn(stream)?.end.cards).toEqual(names);
  });

  it('keeps the last state of a turn that ends before its main phase', () => {
    const hands = handsByTurn(game((b) => b.turnStart(3, ME).move('5', 'swamp', 'library', 'hand', ME, 'draw')));
    expect(hands?.turns[2]).toEqual({ turn: 3, cards: ['Swamp', 'Khan, Vengeful Heart', 'Swamp'], lands: 1 });
  });

  it('never counts a land put straight onto the battlefield as held', () => {
    const hands = handsByTurn(game((b) => b.move('9', 'swamp', 'library', 'battlefield', ME, 'put')));
    expect(hands?.end).toEqual({ cards: ['Swamp', 'Khan, Vengeful Heart'], lands: 2 });
  });

  it('keeps the name a card first showed', () => {
    const hands = handsByTurn(game((b) => b.add('identity', { obj: '4', card: 'robot', face_down: false })));
    expect(hands?.end.cards).toEqual(['Swamp', 'Khan, Vengeful Heart']);
  });

  it('leaves out a card a mulligan put on the bottom', () => {
    const b = new StreamBuilder();
    b.add('game_start', { seats_hand_sizes: { 1: 3, 2: 0 }, library_sizes: { 1: 57, 2: 60 } });
    b.move('1', 'swamp', 'library', 'hand', ME, 'draw');
    b.move('2', 'rat', 'library', 'hand', ME, 'draw');
    b.move('3', 'khan', 'library', 'hand', ME, 'draw');
    b.add('mulligan', { seat: ME, from_size: 7, to_size: 2, bottomed: ['3'] });
    b.turnStart(1, ME).move('3', 'khan', 'hand', 'library', ME, 'put');
    b.phaseTo('Phase_Main1').move('1', 'swamp', 'hand', 'battlefield', ME, 'play_land');
    const hands = handsByTurn(b.build(CARDS, { playerSeat: ME }));
    expect(hands?.turns).toEqual([{ turn: 1, cards: ['Swamp', 'Engine Rat'], lands: 0 }]);
    expect(hands?.end).toEqual({ cards: ['Engine Rat'], lands: 1 });
  });

  it('gives none when the record has a gap', () => {
    // Left the hand without ever being in it.
    expect(handsByTurn(game((b) => b.move('8', 'robot', 'hand', 'stack', ME, 'cast')))).toBeNull();
    // Guessed into it.
    expect(handsByTurn(game((b) => b.move('8', 'robot', 'limbo', 'hand', ME, 'unknown', { inferred: true })))).toBeNull();
    // An opening hand and nothing after it.
    const b = new StreamBuilder();
    b.add('game_start', { seats_hand_sizes: { 1: 1, 2: 0 }, library_sizes: { 1: 59, 2: 60 } });
    b.move('1', 'swamp', 'library', 'hand', ME, 'draw').turnStart(1, ME).phaseTo('Phase_Main1');
    expect(handsByTurn(b.build(CARDS, { playerSeat: ME }))).toBeNull();
    // Cards only counted, never seen.
    const hidden = game();
    const start = hidden.events[0];
    if (start.kind === 'game_start') start.seats_hand_sizes = { 1: 5, 2: 0 };
    expect(handsByTurn(hidden)).toBeNull();
  });
});

describe('fetchGameHands', () => {
  it('reads a replay once, and tries again after a failure', async () => {
    const answers = [new Response('{}', { status: 500 }), Response.json(game())];
    const fetchMock = vi.fn(async () => answers.shift()!);
    vi.stubGlobal('fetch', fetchMock);
    expect(await fetchGameHands('h1')).toBeNull();
    const hands = await fetchGameHands('h1');
    expect(hands?.turns).toHaveLength(2);
    expect(await fetchGameHands('h1')).toBe(hands);
    expect(fetchMock).toHaveBeenCalledTimes(2);
  });
});
