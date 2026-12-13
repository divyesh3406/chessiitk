import os
import sys
import unittest
from datetime import date, datetime, timezone
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

os.environ.setdefault("JWT_SECRET", "test-secret-key-for-unrated-recalc-suite-32b")

from flask import Flask
from flask_jwt_extended import JWTManager, create_access_token
from glicko2 import DEFAULT_RD, DEFAULT_RATING, DEFAULT_VOLATILITY
from rating_recalc import apply_glicko2_ratings_for_event, recalculate_all_club_ratings
from routes.events import events_bp, parse_is_rated
from routes.pairings import pairings_bp


class InMemoryRatingDB:
    """Minimal stateful DB backing events, configs, players, pairings, users, and history."""

    def __init__(self):
        self.users = {
            1: {"iitk_rating": DEFAULT_RATING, "iitk_rd": DEFAULT_RD, "iitk_volatility": DEFAULT_VOLATILITY, "iitk_games_played": 0},
            2: {"iitk_rating": DEFAULT_RATING, "iitk_rd": DEFAULT_RD, "iitk_volatility": DEFAULT_VOLATILITY, "iitk_games_played": 0},
            3: {"iitk_rating": DEFAULT_RATING, "iitk_rd": DEFAULT_RD, "iitk_volatility": DEFAULT_VOLATILITY, "iitk_games_played": 0},
        }
        self.events = {
            1: {"id": 1, "title": "Tourney 1", "event_date": date(2026, 7, 1), "event_end_date": date(2026, 7, 2), "is_rated": True, "created_at": datetime(2026, 7, 1, tzinfo=timezone.utc)},
            2: {"id": 2, "title": "Tourney 2", "event_date": date(2026, 8, 1), "event_end_date": date(2026, 8, 2), "is_rated": True, "created_at": datetime(2026, 8, 1, tzinfo=timezone.utc)},
            3: {"id": 3, "title": "Tourney 3", "event_date": date(2026, 9, 1), "event_end_date": date(2026, 9, 2), "is_rated": True, "created_at": datetime(2026, 9, 1, tzinfo=timezone.utc)},
            4: {"id": 4, "title": "Unrated Blitz", "event_date": date(2026, 10, 1), "event_end_date": date(2026, 10, 1), "is_rated": False, "created_at": datetime(2026, 10, 1, tzinfo=timezone.utc)},
        }
        self.configs = {
            1: {"event_id": 1, "ratings_applied": True, "ratings_applied_at": datetime(2026, 7, 2, tzinfo=timezone.utc)},
            2: {"event_id": 2, "ratings_applied": True, "ratings_applied_at": datetime(2026, 8, 2, tzinfo=timezone.utc)},
            3: {"event_id": 3, "ratings_applied": True, "ratings_applied_at": datetime(2026, 9, 2, tzinfo=timezone.utc)},
            4: {"event_id": 4, "ratings_applied": False, "ratings_applied_at": None},
        }
        self.players = {
            1: [{"id": 11, "user_id": 1}, {"id": 12, "user_id": 3}],
            2: [{"id": 21, "user_id": 1}, {"id": 22, "user_id": 2}, {"id": 23, "user_id": 3}],
            3: [{"id": 31, "user_id": 1}, {"id": 32, "user_id": 3}],
            4: [{"id": 41, "user_id": 1}, {"id": 42, "user_id": 2}],
        }
        self.pairings = {
            1: [{"white_player_id": 11, "black_player_id": 12, "result": "1-0", "is_bye": False}],
            2: [
                {"white_player_id": 21, "black_player_id": 22, "result": "0-1", "is_bye": False},
                {"white_player_id": 22, "black_player_id": 23, "result": "1-0", "is_bye": False},
                {"white_player_id": 21, "black_player_id": 23, "result": "1/2-1/2", "is_bye": False},
            ],
            3: [{"white_player_id": 32, "black_player_id": 31, "result": "0-1", "is_bye": False}],
            4: [{"white_player_id": 41, "black_player_id": 42, "result": "1-0", "is_bye": False}],
        }
        self.history = []

    def handle_sql(self, sql, params):
        norm = " ".join(sql.split())

        if norm == "SELECT DISTINCT user_id FROM tournament_rating_history WHERE event_id = %s":
            ev_id = params[0]
            uids = sorted({row["user_id"] for row in self.history if row["event_id"] == ev_id})
            return [(u,) for u in uids], [("user_id",)], len(uids)

        if norm == "SELECT DISTINCT user_id FROM tournament_rating_history":
            uids = sorted({row["user_id"] for row in self.history})
            return [(u,) for u in uids], [("user_id",)], len(uids)

        if norm == "DELETE FROM events WHERE id = %s":
            ev_id = params[0]
            if ev_id not in self.events:
                return [], [], 0
            del self.events[ev_id]
            self.configs.pop(ev_id, None)
            self.players.pop(ev_id, None)
            self.pairings.pop(ev_id, None)
            self.history = [h for h in self.history if h["event_id"] != ev_id]
            return [], [], 1

        if norm.startswith("UPDATE tournament_configs tc SET ratings_applied = FALSE"):
            for ev_id, cfg in self.configs.items():
                if ev_id in self.events and not self.events[ev_id]["is_rated"] and cfg["ratings_applied"]:
                    cfg["ratings_applied"] = False
                    cfg["ratings_applied_at"] = None
            return [], [], 0

        if norm == "DELETE FROM tournament_rating_history":
            cnt = len(self.history)
            self.history.clear()
            return [], [], cnt

        if norm.startswith("UPDATE users SET iitk_rating = %s, iitk_rd = %s, iitk_volatility = %s, iitk_games_played = 0 WHERE id = ANY(%s)"):
            rtg, rd, vol, uids = params
            for uid in uids:
                self.users[uid] = {"iitk_rating": rtg, "iitk_rd": rd, "iitk_volatility": vol, "iitk_games_played": 0}
            return [], [], len(uids)

        if "FROM events e JOIN tournament_configs tc ON tc.event_id = e.id WHERE COALESCE(e.is_rated, TRUE) = TRUE" in norm:
            eligible = [
                ev
                for ev_id, ev in self.events.items()
                if ev["is_rated"] and self.configs.get(ev_id, {}).get("ratings_applied")
            ]
            eligible.sort(key=lambda e: (e["event_end_date"] or e["event_date"], e["id"]))
            return [(e["id"],) for e in eligible], [("id",)], len(eligible)

        if norm.startswith("SELECT id, user_id FROM tournament_players WHERE event_id = %s"):
            ev_id = params[0]
            rows = [(p["id"], p["user_id"]) for p in self.players.get(ev_id, [])]
            return rows, [("id",), ("user_id",)], len(rows)

        if norm.startswith("SELECT white_player_id, black_player_id, result, is_bye FROM tournament_pairings WHERE event_id = %s"):
            ev_id = params[0]
            rows = [(p["white_player_id"], p["black_player_id"], p["result"], p["is_bye"]) for p in self.pairings.get(ev_id, [])]
            return rows, [("white_player_id",), ("black_player_id",), ("result",), ("is_bye",)], len(rows)

        if norm.startswith("SELECT id, COALESCE(iitk_rating"):
            uids = params[3]
            rows = [
                (uid, self.users[uid]["iitk_rating"], self.users[uid]["iitk_rd"], self.users[uid]["iitk_volatility"])
                for uid in uids
                if uid in self.users
            ]
            return rows, [], len(rows)

        if norm.startswith("UPDATE users SET iitk_rating = %s, iitk_rd = %s, iitk_volatility = %s, iitk_games_played = COALESCE"):
            rtg, rd, vol, gp, uid = params
            self.users[uid]["iitk_rating"] = rtg
            self.users[uid]["iitk_rd"] = rd
            self.users[uid]["iitk_volatility"] = vol
            self.users[uid]["iitk_games_played"] += gp
            return [], [], 1

        if norm.startswith("INSERT INTO tournament_rating_history"):
            ev_id, uid, rb, rdb, ra, rda, vol, gp, score = params
            self.history.append({
                "event_id": ev_id,
                "user_id": uid,
                "rating_before": rb,
                "rd_before": rdb,
                "rating_after": ra,
                "rd_after": rda,
                "volatility_after": vol,
                "games_played": gp,
                "score": score,
            })
            return [], [], 1

        if "FROM events WHERE id = %s" in norm:
            ev_id = params[0]
            ev = self.events.get(ev_id)
            if not ev:
                return [], [], 0
            cols = ["id", "title", "event_type", "short_description", "event_date", "event_end_date", "event_time", "location", "format", "is_rated"]
            row = (ev["id"], ev["title"], "Tournament", "", ev["event_date"], ev["event_end_date"], "10:00", "SAC", "Swiss", ev["is_rated"])
            return [row], [(c,) for c in cols], 1

        raise AssertionError(f"Unhandled SQL in InMemoryRatingDB: {norm}")


class FakeCursor:
    def __init__(self, db):
        self.db = db
        self.description = []
        self._rows = []
        self.rowcount = 0

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        return False

    def execute(self, sql, params=None):
        self._rows, self.description, self.rowcount = self.db.handle_sql(sql, params or ())

    def fetchone(self):
        return self._rows[0] if self._rows else None

    def fetchall(self):
        return list(self._rows)

    def close(self):
        pass


class FakeConnection:
    def __init__(self, db):
        self.db = db
        self.committed = False

    def cursor(self):
        return FakeCursor(self.db)

    def commit(self):
        self.committed = True

    def rollback(self):
        pass

    def close(self):
        pass


class UnratedAndRecalcTests(unittest.TestCase):
    def setUp(self):
        self.app = Flask(__name__)
        self.app.config["JWT_SECRET_KEY"] = os.environ["JWT_SECRET"]
        JWTManager(self.app)
        self.app.register_blueprint(events_bp)
        self.app.register_blueprint(pairings_bp)
        self.client = self.app.test_client()

        with self.app.app_context():
            self.admin_token = create_access_token(
                identity="sec@iitk.ac.in",
                additional_claims={"role": "secretary", "is_admin": True, "user_id": 1},
            )

    def test_parse_is_rated(self):
        self.assertTrue(parse_is_rated(None, default=True))
        self.assertTrue(parse_is_rated(True))
        self.assertFalse(parse_is_rated(False))
        self.assertFalse(parse_is_rated("false"))
        self.assertFalse(parse_is_rated("unrated"))
        self.assertTrue(parse_is_rated("true"))

    def test_create_unrated_event_blocks_rating_application(self):
        captured = []

        class CaptureCursor:
            description = []
            rowcount = 1

            def execute(self, sql, params=None):
                captured.append((sql, params))

            def close(self):
                pass

        class CaptureConn:
            def cursor(self):
                return CaptureCursor()

            def commit(self):
                pass

            def close(self):
                pass

        with patch("routes.events.get_db_connection", return_value=CaptureConn()):
            res_create = self.client.post(
                "/api/events",
                headers={"Authorization": f"Bearer {self.admin_token}"},
                json={
                    "title": "Casual Fun Arena",
                    "event_type": "Tournament",
                    "event_date": "2027-02-05",
                    "event_time": "06:00 PM",
                    "is_rated": False,
                },
            )
            self.assertEqual(res_create.status_code, 201)
            self.assertFalse(captured[-1][1][-2])  # is_rated stored as False

        # Attempting to apply ratings to an unrated tournament must return 400
        db = InMemoryRatingDB()
        with patch("routes.pairings.get_db_connection", return_value=FakeConnection(db)):
            res_apply = self.client.post(
                "/api/admin/events/4/pairings/apply-ratings",
                headers={"Authorization": f"Bearer {self.admin_token}"},
            )
            self.assertEqual(res_apply.status_code, 400)
            self.assertIn("unrated", res_apply.get_json()["error"].lower())

    def test_deleting_rated_tournament_recalculates_ratings_without_it(self):
        # Reference DB where Tourney 2 never existed (only Tourney 1 and Tourney 3)
        ref_db = InMemoryRatingDB()
        with FakeCursor(ref_db) as cur:
            apply_glicko2_ratings_for_event(cur, 1)
            apply_glicko2_ratings_for_event(cur, 3)

        # Full DB where Tourneys 1, 2, 3 all ran, and then Tourney 2 is deleted via API
        full_db = InMemoryRatingDB()
        with FakeCursor(full_db) as cur:
            apply_glicko2_ratings_for_event(cur, 1)
            apply_glicko2_ratings_for_event(cur, 2)
            apply_glicko2_ratings_for_event(cur, 3)

        # Confirm user 2 (Bob) gained rating in Tourney 2 before deletion
        self.assertGreater(full_db.users[2]["iitk_rating"], DEFAULT_RATING)
        self.assertEqual(full_db.users[2]["iitk_games_played"], 2)

        with patch("routes.events.get_db_connection", return_value=FakeConnection(full_db)):
            res_del = self.client.delete(
                "/api/events/2",
                headers={"Authorization": f"Bearer {self.admin_token}"},
            )
            self.assertEqual(res_del.status_code, 200)
            body = res_del.get_json()
            self.assertTrue(body["recalculated_ratings"])
            self.assertEqual(body["recalculation"]["replayed_events"], 2)

        # Bob (only played Tourney 2) must revert cleanly to 1000 / RD 350 / 0 games
        self.assertAlmostEqual(full_db.users[2]["iitk_rating"], DEFAULT_RATING, places=6)
        self.assertAlmostEqual(full_db.users[2]["iitk_rd"], DEFAULT_RD, places=6)
        self.assertEqual(full_db.users[2]["iitk_games_played"], 0)

        # Alice (1) and Carol (3) must match reference replay [1, 3] identically
        for uid in (1, 3):
            self.assertAlmostEqual(full_db.users[uid]["iitk_rating"], ref_db.users[uid]["iitk_rating"], places=6)
            self.assertAlmostEqual(full_db.users[uid]["iitk_rd"], ref_db.users[uid]["iitk_rd"], places=6)
            self.assertAlmostEqual(full_db.users[uid]["iitk_volatility"], ref_db.users[uid]["iitk_volatility"], places=6)
            self.assertEqual(full_db.users[uid]["iitk_games_played"], ref_db.users[uid]["iitk_games_played"])

        # Deleting an unrated event with no rating history does NOT trigger recalculation
        with patch("routes.events.get_db_connection", return_value=FakeConnection(full_db)):
            res_del_unrated = self.client.delete(
                "/api/events/4",
                headers={"Authorization": f"Bearer {self.admin_token}"},
            )
            self.assertEqual(res_del_unrated.status_code, 200)
            self.assertFalse(res_del_unrated.get_json()["recalculated_ratings"])


if __name__ == "__main__":
    unittest.main()
