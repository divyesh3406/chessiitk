import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from glicko2 import (
    DEFAULT_RD,
    DEFAULT_RATING,
    DEFAULT_VOLATILITY,
    GlickoMatch,
    GlickoPlayer,
    format_iitk_rating,
    rate_tournament_glicko2,
    update_player_glicko2,
)


class Glicko2Tests(unittest.TestCase):
    def test_glickman_paper_example_shifted_to_base_1000(self):
        # Mark Glickman's official Glicko-2 example (shifted from 1500 base to 1000 base):
        # Player at 1000 (RD=200, sigma=0.06) plays:
        #   - Win vs 900 (RD=30)
        #   - Loss vs 1050 (RD=100)
        #   - Loss vs 1200 (RD=300)
        # Paper result (1500 base): R'=1464.06, RD'=151.52, sigma'=0.05999
        # Shifted to 1000 base: R'=964.06, RD'=151.52, sigma'=0.05999
        player = GlickoPlayer(player_id=1, rating=1000.0, rd=200.0, volatility=0.06)
        matches = [
            GlickoMatch(opponent_rating=900.0, opponent_rd=30.0, score=1.0),
            GlickoMatch(opponent_rating=1050.0, opponent_rd=100.0, score=0.0),
            GlickoMatch(opponent_rating=1200.0, opponent_rd=300.0, score=0.0),
        ]
        res = update_player_glicko2(player, matches)
        self.assertAlmostEqual(res.rating_after, 964.06, places=1)
        self.assertAlmostEqual(res.rd_after, 151.52, places=1)
        self.assertAlmostEqual(res.volatility_after, 0.05999, places=4)

    def test_no_inactivity_rd_increase_when_zero_games(self):
        player = GlickoPlayer(player_id=2, rating=1120.0, rd=95.0, volatility=0.06)
        res = update_player_glicko2(player, [])
        self.assertEqual(res.rating_after, 1120.0)
        self.assertEqual(res.rd_after, 95.0)
        self.assertEqual(res.volatility_after, 0.06)
        self.assertEqual(res.games_played, 0)

    def test_rd_decreases_and_ratings_update_simultaneously_in_tournament(self):
        players = {
            1: GlickoPlayer(player_id=1, rating=DEFAULT_RATING, rd=DEFAULT_RD, volatility=DEFAULT_VOLATILITY),
            2: GlickoPlayer(player_id=2, rating=DEFAULT_RATING, rd=DEFAULT_RD, volatility=DEFAULT_VOLATILITY),
            3: GlickoPlayer(player_id=3, rating=DEFAULT_RATING, rd=DEFAULT_RD, volatility=DEFAULT_VOLATILITY),
        }
        games = [
            (1, 2, "1-0"),
            (1, 3, "1-0"),
            (2, 3, "1/2-1/2"),
            (1, 2, "BYE"),
            (2, 3, "1-0F"),
        ]
        updates = rate_tournament_glicko2(players, games)
        self.assertEqual(set(updates.keys()), {1, 2, 3})
        # Player 1 went 2/2 -> gained rating, RD decreased
        self.assertGreater(updates[1].rating_after, 1000.0)
        self.assertLess(updates[1].rd_after, DEFAULT_RD)
        self.assertEqual(updates[1].games_played, 2)
        # Player 3 went 0.5/2 -> lost rating, RD decreased
        self.assertLess(updates[3].rating_after, 1000.0)
        self.assertLess(updates[3].rd_after, DEFAULT_RD)
        self.assertEqual(updates[3].games_played, 2)

    def test_format_provisional_flag(self):
        self.assertEqual(format_iitk_rating(1000.0, 350.0), "1000?")
        self.assertEqual(format_iitk_rating(1142.6, 111.0), "1143?")
        self.assertEqual(format_iitk_rating(1142.6, 109.5), "1143")


if __name__ == "__main__":
    unittest.main()
