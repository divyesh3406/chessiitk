import os
import sys
import unittest
from datetime import date, datetime, timezone
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

os.environ.setdefault("JWT_SECRET", "test-secret-key-for-player-stats-suite-32b")

from flask import Flask
from flask_jwt_extended import JWTManager, create_access_token
from player_stats import compute_player_profile_stats
from routes.auth import auth_bp


class FakeCursor:
    def __init__(self, handler):
        self.handler = handler
        self.description = []
        self._rows = []

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        return False

    def execute(self, sql, params=None):
        self._rows, self.description = self.handler(sql, params or ())

    def fetchone(self):
        return self._rows[0] if self._rows else None

    def fetchall(self):
        return list(self._rows)


class FakeConnection:
    def __init__(self, handler):
        self.handler = handler

    def cursor(self):
        return FakeCursor(self.handler)

    def close(self):
        pass


class PlayerStatsTests(unittest.TestCase):
    def setUp(self):
        self.app = Flask(__name__)
        self.app.config["JWT_SECRET_KEY"] = os.environ["JWT_SECRET"]
        JWTManager(self.app)
        self.app.register_blueprint(auth_bp, url_prefix="/api")
        self.client = self.app.test_client()

        with self.app.app_context():
            self.alice_token = create_access_token(
                identity="alice24@iitk.ac.in",
                additional_claims={"role": "member", "is_admin": False, "user_id": 7},
            )
            self.bob_token = create_access_token(
                identity="bob24@iitk.ac.in",
                additional_claims={"role": "member", "is_admin": False, "user_id": 8},
            )

    def test_new_player_returns_zeroed_stats_and_hides_rd(self):
        def handler(sql, _params):
            normalized = " ".join(sql.split())
            if "SELECT to_regclass" in normalized:
                return [(False,)], [("exists_flag",)]
            return [], [("id",)]

        cur = FakeCursor(handler)
        stats = compute_player_profile_stats(
            cur,
            {
                "id": 9,
                "email": "newbie25@iitk.ac.in",
                "secondary_email": "",
                "name": "Newbie",
                "roll_no": "250001",
                "iitk_rating": 1000.0,
                "iitk_rd": 350.0,
                "iitk_games_played": 0,
            },
        )

        self.assertEqual(stats["current_rating"], 1000)
        self.assertTrue(stats["is_provisional"])
        self.assertEqual(stats["peak_rating"], 1000)
        self.assertEqual(stats["wins"], 0)
        self.assertEqual(stats["losses"], 0)
        self.assertEqual(stats["draws"], 0)
        self.assertEqual(stats["total_games"], 0)
        self.assertEqual(stats["rating_progression"], [])
        self.assertEqual(stats["tournament_history"], [])
        self.assertNotIn("iitk_rd", stats)

    def test_rating_progression_peak_wld_and_tournament_history(self):
        def handler(sql, params):
            normalized = " ".join(sql.split())
            if "FROM tournament_rating_history trh" in normalized:
                cols = [
                    "event_id", "title", "event_date", "event_end_date", "event_type", "format",
                    "rating_before", "rating_after", "games_played", "score", "applied_at",
                ]
                rows = [
                    (
                        11, "Autumn Rapid", date(2026, 9, 10), date(2026, 9, 10), "Tournament", "Swiss",
                        1000.0, 1185.4, 3, 2.5, datetime(2026, 9, 10, 18, 0, tzinfo=timezone.utc),
                    ),
                    (
                        24, "temp", date(2026, 12, 20), date(2026, 12, 21), "Tournament", "Swiss",
                        1185.4, 1140.2, 2, 0.5, datetime(2026, 12, 21, 18, 0, tzinfo=timezone.utc),
                    ),
                ]
                return rows, [(c,) for c in cols]

            if "FROM tournament_players tp" in normalized:
                cols = [
                    "tp_id", "event_id", "user_id", "seed_no", "title", "event_date", "event_end_date",
                    "event_type", "format", "tournament_status", "ratings_applied",
                ]
                rows = [
                    (101, 24, 7, 1, "temp", date(2026, 12, 20), date(2026, 12, 21), "Tournament", "Swiss", "completed", True),
                    (51, 11, 7, 1, "Autumn Rapid", date(2026, 9, 10), date(2026, 9, 10), "Tournament", "Swiss", "completed", True),
                ]
                return rows, [(c,) for c in cols]

            if "WHERE white_player_id = ANY" in normalized:
                cols = ["event_id", "round_number", "white_player_id", "black_player_id", "result", "is_bye"]
                rows = [
                    # Event 11: 2 wins, 1 draw
                    (11, 1, 51, 52, "1-0", False),
                    (11, 2, 53, 51, "0-1", False),
                    (11, 3, 51, 54, "1/2-1/2", False),
                    # Event 24: 1 loss, 1 draw, 1 bye (bye does not add to W/L/D)
                    (24, 1, 101, 102, "0-1", False),
                    (24, 2, 103, 101, "1/2-1/2", False),
                    (24, 3, 101, None, "BYE", True),
                ]
                return rows, [(c,) for c in cols]

            if "FROM tournament_players WHERE event_id = %s" in normalized:
                ev_id = params[0]
                cols = ["id", "name", "roll_no", "chess_username", "rating", "title", "seed_no", "is_active"]
                if ev_id == 11:
                    rows = [
                        (51, "Alice", "240010", "alice_c", 1000, "", 1, True),
                        (52, "Opp1", "240011", "opp1", 1000, "", 2, True),
                        (53, "Opp2", "240012", "opp2", 1000, "", 3, True),
                        (54, "Opp3", "240013", "opp3", 1000, "", 4, True),
                    ]
                else:
                    rows = [
                        (101, "Alice", "240010", "alice_c", 1185, "", 1, True),
                        (102, "Bob", "240014", "bob_c", 1050, "", 2, True),
                        (103, "Charlie", "240015", "charlie_c", 1020, "", 3, True),
                    ]
                return rows, [(c,) for c in cols]

            if "FROM tournament_pairings WHERE event_id = %s" in normalized:
                ev_id = params[0]
                cols = ["round_number", "board_number", "white_player_id", "black_player_id", "result", "is_bye"]
                if ev_id == 11:
                    rows = [
                        (1, 1, 51, 52, "1-0", False),
                        (1, 2, 53, 54, "1-0", False),
                        (2, 1, 53, 51, "0-1", False),
                        (3, 1, 51, 54, "1/2-1/2", False),
                    ]
                else:
                    rows = [
                        (1, 1, 101, 102, "0-1", False),
                        (2, 1, 103, 101, "1/2-1/2", False),
                        (3, 1, 101, None, "BYE", True),
                    ]
                return rows, [(c,) for c in cols]

            if "SELECT to_regclass" in normalized:
                return [(False,)], [("exists_flag",)]

            return [], [("id",)]

        cur = FakeCursor(handler)
        stats = compute_player_profile_stats(
            cur,
            {
                "id": 7,
                "email": "alice24@iitk.ac.in",
                "secondary_email": "",
                "name": "Alice",
                "roll_no": "240010",
                "iitk_rating": 1140.2,
                "iitk_rd": 95.0,
                "iitk_games_played": 5,
            },
        )

        self.assertEqual(stats["current_rating"], 1140)
        self.assertFalse(stats["is_provisional"])
        # Peak was Autumn Rapid (1185), higher than current 1140
        self.assertEqual(stats["peak_rating"], 1185)
        self.assertEqual(stats["peak_event_title"], "Autumn Rapid")
        self.assertEqual(stats["peak_date"], "2026-09-10")

        self.assertEqual(stats["wins"], 2)
        self.assertEqual(stats["losses"], 1)
        self.assertEqual(stats["draws"], 2)
        self.assertEqual(stats["total_games"], 5)
        self.assertEqual(stats["win_rate"], 40.0)

        # Progression has baseline + 2 events
        self.assertEqual(len(stats["rating_progression"]), 3)
        self.assertTrue(stats["rating_progression"][0]["is_baseline"])
        self.assertEqual(stats["rating_progression"][0]["rating"], 1000)
        self.assertEqual(stats["rating_progression"][1]["delta"], 185)
        self.assertEqual(stats["rating_progression"][2]["delta"], -45)

        # Tournament history newest first
        self.assertEqual(len(stats["tournament_history"]), 2)
        self.assertEqual(stats["tournament_history"][0]["title"], "temp")
        self.assertEqual(stats["tournament_history"][0]["rating_delta"], -45)
        self.assertEqual(stats["tournament_history"][1]["title"], "Autumn Rapid")
        self.assertEqual(stats["tournament_history"][1]["rank"], 1)

    def test_profile_stats_endpoint_auth_and_response(self):
        res_anon = self.client.get("/api/user/profile/alice24@iitk.ac.in/stats")
        self.assertEqual(res_anon.status_code, 401)

        res_cross = self.client.get(
            "/api/user/profile/alice24@iitk.ac.in/stats",
            headers={"Authorization": f"Bearer {self.bob_token}"},
        )
        self.assertEqual(res_cross.status_code, 403)

        def db_handler(sql, _params):
            normalized = " ".join(sql.split())
            if "FROM users" in normalized:
                cols = ["id", "email", "secondary_email", "name", "roll_no", "iitk_rating", "iitk_rd", "iitk_games_played"]
                return [(7, "alice24@iitk.ac.in", "", "Alice", "240010", 1125.0, 105.0, 5)], [(c,) for c in cols]
            if "SELECT to_regclass" in normalized:
                return [(False,)], [("exists_flag",)]
            return [], [("id",)]

        with patch("routes.auth.get_db_connection", return_value=FakeConnection(db_handler)):
            res_ok = self.client.get(
                "/api/user/profile/alice24@iitk.ac.in/stats",
                headers={"Authorization": f"Bearer {self.alice_token}"},
            )
            self.assertEqual(res_ok.status_code, 200)
            body = res_ok.get_json()
            self.assertEqual(body["current_rating"], 1125)
            self.assertFalse(body["is_provisional"])
            self.assertNotIn("iitk_rd", body)


if __name__ == "__main__":
    unittest.main()
