import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fide_pairing import (
    PREF_ABSOLUTE,
    PREF_MILD,
    PREF_NONE,
    PREF_STRONG,
    PlayerRecord,
    allocate_colors,
    compute_player_states,
    compute_standings,
    generate_fide_pairings,
    get_color_preference,
    seed_players,
)


def make_players(count: int, ratings=None) -> list[PlayerRecord]:
    players = []
    for i in range(1, count + 1):
        rating = ratings[i - 1] if ratings else (2000 - (i - 1) * 50)
        players.append(
            PlayerRecord(
                id=i,
                name=f"Player {i:02d}",
                roll_no=f"230{i:03d}",
                chess_username=f"player_{i}",
                rating=rating,
                seed_no=i,
            )
        )
    return players


class FideSeedingTests(unittest.TestCase):
    def test_seed_players_orders_by_rating_title_then_name(self):
        raw = [
            PlayerRecord(id=1, name="Zara", rating=1500, title=""),
            PlayerRecord(id=2, name="Aarav", rating=1500, title=""),
            PlayerRecord(id=3, name="Mohit", rating=1500, title="FM"),
            PlayerRecord(id=4, name="Kabir", rating=1800, title=""),
            PlayerRecord(id=5, name="Unrated B", rating=0, title=""),
            PlayerRecord(id=6, name="Unrated A", rating=0, title=""),
        ]
        seeded = seed_players(raw)
        self.assertEqual([p.name for p in seeded], ["Kabir", "Mohit", "Aarav", "Zara", "Unrated A", "Unrated B"])
        self.assertEqual([p.seed_no for p in seeded], [1, 2, 3, 4, 5, 6])


class FideRoundOneTests(unittest.TestCase):
    def test_round_one_even_dutch_split_and_alternating_colors(self):
        players = make_players(8)
        boards = generate_fide_pairings(players, [], round_number=1, initial_color="W")
        self.assertEqual(len(boards), 4)
        # Seed 1 (W) vs Seed 5 (B)
        self.assertEqual((boards[0].white_player_id, boards[0].black_player_id), (1, 5))
        # Seed 6 (W) vs Seed 2 (B) -> Seed 2 gets Black in Round 1!
        self.assertEqual((boards[1].white_player_id, boards[1].black_player_id), (6, 2))
        # Seed 3 (W) vs Seed 7 (B)
        self.assertEqual((boards[2].white_player_id, boards[2].black_player_id), (3, 7))
        # Seed 8 (W) vs Seed 4 (B)
        self.assertEqual((boards[3].white_player_id, boards[3].black_player_id), (8, 4))

    def test_round_one_odd_gives_lowest_seed_bye(self):
        players = make_players(9)
        boards = generate_fide_pairings(players, [], round_number=1, initial_color="W")
        self.assertEqual(len(boards), 5)
        self.assertFalse(boards[0].is_bye)
        self.assertEqual((boards[0].white_player_id, boards[0].black_player_id), (1, 5))
        self.assertTrue(boards[4].is_bye)
        self.assertEqual(boards[4].white_player_id, 9)
        self.assertIsNone(boards[4].black_player_id)
        self.assertEqual(boards[4].result, "BYE")


class FideColorPreferenceAndAllocationTests(unittest.TestCase):
    def test_color_preference_strengths(self):
        p = PlayerRecord(id=1, name="P1", rating=1600, seed_no=1)
        # 0 games
        st0 = compute_player_states([p], {})[1]
        self.assertEqual(get_color_preference(st0), (None, PREF_NONE))

        # 1 white -> strong B
        st1 = compute_player_states([p, PlayerRecord(id=2, name="P2", seed_no=2)], [
            {"round_number": 1, "white_player_id": 1, "black_player_id": 2, "result": "1-0", "is_bye": False}
        ])[1]
        self.assertEqual(get_color_preference(st1), ("B", PREF_STRONG))

        # 2 whites -> absolute B
        st2 = compute_player_states([p, PlayerRecord(id=2, name="P2", seed_no=2), PlayerRecord(id=3, name="P3", seed_no=3)], [
            {"round_number": 1, "white_player_id": 1, "black_player_id": 2, "result": "1-0", "is_bye": False},
            {"round_number": 2, "white_player_id": 1, "black_player_id": 3, "result": "1/2-1/2", "is_bye": False},
        ])[1]
        self.assertEqual(get_color_preference(st2), ("B", PREF_ABSOLUTE))

        # W then B -> diff 0, mild W
        st3 = compute_player_states([p, PlayerRecord(id=2, name="P2", seed_no=2), PlayerRecord(id=3, name="P3", seed_no=3)], [
            {"round_number": 1, "white_player_id": 1, "black_player_id": 2, "result": "1-0", "is_bye": False},
            {"round_number": 2, "white_player_id": 3, "black_player_id": 1, "result": "0-1", "is_bye": False},
        ])[1]
        self.assertEqual(get_color_preference(st3), ("W", PREF_MILD))

    def test_color_allocation_5_2_3_history_tiebreak(self):
        # P1 played W, B (wants W mild); P2 played W, B (wants W mild) -> tie -> higher rank P1 gets W
        # P3 played B, B, W, W? Wait: P1=[B, W], P2=[W, B] -> opposite prefs.
        # Test both mild W with differing history: P1=[W, W, B, B] (diff 0, wants W), P2=[B, W, W, B] (diff 0, wants W)
        players = make_players(6)
        hist = [
            # R1: P1=W, P2=B
            {"round_number": 1, "white_player_id": 1, "black_player_id": 2, "result": "1-0", "is_bye": False},
            # R2: P1=W, P2=W (against others)
            {"round_number": 2, "white_player_id": 1, "black_player_id": 3, "result": "1-0", "is_bye": False},
            {"round_number": 2, "white_player_id": 2, "black_player_id": 4, "result": "1-0", "is_bye": False},
            # R3: P1=B, P2=W
            {"round_number": 3, "white_player_id": 5, "black_player_id": 1, "result": "0-1", "is_bye": False},
            {"round_number": 3, "white_player_id": 2, "black_player_id": 6, "result": "1-0", "is_bye": False},
            # R4: P1=B, P2=B
            {"round_number": 4, "white_player_id": 3, "black_player_id": 1, "result": "0-1", "is_bye": False},
            {"round_number": 4, "white_player_id": 5, "black_player_id": 2, "result": "0-1", "is_bye": False},
        ]
        states = compute_player_states(players, hist)
        # Both P1 and P2 have 4 pts and diff 0, both last played B so both want W (Mild).
        # Going backwards: R4 both B, R3 P1 had B while P2 had W -> P1 had opposite of W more recently -> P1 gets W!
        white, black = allocate_colors(states[1], states[2])
        self.assertEqual(white.id, 1)
        self.assertEqual(black.id, 2)


class FideMultiRoundSimulationTests(unittest.TestCase):
    def _simulate_tournament(self, num_players: int, num_rounds: int):
        players = make_players(num_players)
        history = []

        for r in range(1, num_rounds + 1):
            boards = generate_fide_pairings(players, history, round_number=r, initial_color="W")

            # Verify every active player appears exactly once
            seen_ids = []
            for b in boards:
                seen_ids.append(b.white_player_id)
                if b.black_player_id is not None:
                    seen_ids.append(b.black_player_id)
            self.assertEqual(sorted(seen_ids), [p.id for p in players], f"Round {r} missing/duplicate player")

            # Assign realistic deterministic results (higher seed wins on odd boards, draw/upset mix)
            for idx, b in enumerate(boards):
                if b.is_bye:
                    res = b.result
                else:
                    if (idx + r) % 4 == 0:
                        res = "1/2-1/2"
                    elif b.white_player_id < b.black_player_id:
                        res = "1-0"
                    else:
                        res = "0-1"
                history.append({
                    "round_number": r,
                    "board_number": b.board_number,
                    "white_player_id": b.white_player_id,
                    "black_player_id": b.black_player_id,
                    "result": res,
                    "is_bye": b.is_bye,
                })

        # Verify all FIDE Absolute Rules across the entire tournament!
        played_pairs = set()
        bye_recipients = set()
        color_seq = {p.id: [] for p in players}

        for row in history:
            w = row["white_player_id"]
            b = row["black_player_id"]
            if row["is_bye"]:
                self.assertNotIn(w, bye_recipients, "C.2 violated: duplicate pairing-allocated bye")
                bye_recipients.add(w)
            else:
                pair = tuple(sorted((w, b)))
                self.assertNotIn(pair, played_pairs, f"C.1 violated: rematch {pair}")
                played_pairs.add(pair)
                color_seq[w].append("W")
                color_seq[b].append("B")

        for pid, seq in color_seq.items():
            joined = "".join(seq)
            self.assertNotIn("WWW", joined, f"C.3 violated for player {pid}: {joined}")
            self.assertNotIn("BBB", joined, f"C.3 violated for player {pid}: {joined}")
            diff = seq.count("W") - seq.count("B")
            self.assertLessEqual(abs(diff), 2, f"C.3 color diff violated for player {pid}: {joined}")

        standings = compute_standings(players, history)
        self.assertEqual(len(standings), num_players)
        self.assertEqual([row["rank"] for row in standings], list(range(1, num_players + 1)))

    def test_five_round_swiss_12_players(self):
        self._simulate_tournament(12, 5)

    def test_five_round_swiss_11_players_odd(self):
        self._simulate_tournament(11, 5)

    def test_five_round_swiss_8_players(self):
        self._simulate_tournament(8, 5)

    def test_seven_round_swiss_24_players(self):
        self._simulate_tournament(24, 7)

    def test_seven_round_swiss_23_players_odd(self):
        self._simulate_tournament(23, 7)

    def test_ten_round_swiss_20_players(self):
        players = seed_players(make_players(20))
        history = []
        played_pairs = set()

        for r in range(1, 11):
            boards = generate_fide_pairings(players, history, r)
            self.assertEqual(len(boards), 10)
            for idx, b in enumerate(boards):
                self.assertFalse(b.is_bye)
                pair = tuple(sorted((b.white_player_id, b.black_player_id)))
                self.assertNotIn(pair, played_pairs, f"C.1 violated in round {r}: rematch {pair}")
                played_pairs.add(pair)
                if (idx + r) % 4 == 0:
                    res = "1/2-1/2"
                elif b.white_player_id < b.black_player_id:
                    res = "1-0"
                else:
                    res = "0-1"
                history.append({
                    "round_number": r,
                    "board_number": b.board_number,
                    "white_player_id": b.white_player_id,
                    "black_player_id": b.black_player_id,
                    "result": res,
                    "is_bye": False,
                })

        standings = compute_standings(players, history)
        self.assertEqual(len(standings), 20)
        self.assertEqual([row["rank"] for row in standings], list(range(1, 21)))


if __name__ == "__main__":
    unittest.main()
