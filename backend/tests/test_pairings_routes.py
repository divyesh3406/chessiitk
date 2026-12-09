import os
import sys
import unittest
from datetime import date, datetime
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

os.environ.setdefault("JWT_SECRET", "test-secret-key-for-pairings-suite-32bytes")

from flask import Flask
from flask_jwt_extended import JWTManager, create_access_token
from routes.pairings import pairings_bp


class FakeCursor:
    def __init__(self, handler):
        self.handler = handler
        self.description = []
        self._rows = []
        self.rowcount = 0

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        return False

    def execute(self, sql, params=None):
        self._rows, self.description, self.rowcount = self.handler(sql, params or ())

    def fetchone(self):
        return self._rows[0] if self._rows else None

    def fetchall(self):
        return list(self._rows)

    def close(self):
        pass


class FakeConnection:
    def __init__(self, handler):
        self.handler = handler
        self.committed = False
        self.rolled_back = False

    def cursor(self):
        return FakeCursor(self.handler)

    def commit(self):
        self.committed = True

    def rollback(self):
        self.rolled_back = True

    def close(self):
        pass


class PairingsRoutesSecurityAndFlowTests(unittest.TestCase):
    def setUp(self):
        self.app = Flask(__name__)
        self.app.config["JWT_SECRET_KEY"] = os.environ["JWT_SECRET"]
        JWTManager(self.app)
        self.app.register_blueprint(pairings_bp)
        self.client = self.app.test_client()

        with self.app.app_context():
            self.member_token = create_access_token(
                identity="student@iitk.ac.in",
                additional_claims={"role": "member", "is_admin": False, "user_id": 2, "token_version": 0},
            )
            self.admin_token = create_access_token(
                identity="admin@iitk.ac.in",
                additional_claims={"role": "secretary", "is_admin": True, "user_id": 1, "token_version": 0},
            )

    def test_admin_endpoints_reject_unauthenticated_and_non_admin_users(self):
        endpoints = [
            ("GET", "/api/admin/events/1/pairings/registration-count"),
            ("PUT", "/api/admin/events/1/pairings/config"),
            ("POST", "/api/admin/events/1/pairings/sync-players"),
            ("POST", "/api/admin/events/1/pairings/players"),
            ("PUT", "/api/admin/events/1/pairings/players/1"),
            ("DELETE", "/api/admin/events/1/pairings/players/1"),
            ("POST", "/api/admin/events/1/pairings/reseed"),
            ("POST", "/api/admin/events/1/pairings/rounds/generate"),
            ("PUT", "/api/admin/events/1/pairings/rounds/1/boards/1"),
            ("DELETE", "/api/admin/events/1/pairings/rounds/1"),
            ("POST", "/api/admin/events/1/pairings/publish-standings"),
        ]
        for method, path in endpoints:
            res_anon = self.client.open(path, method=method, json={})
            self.assertEqual(res_anon.status_code, 401, f"{method} {path} should require JWT")

            res_member = self.client.open(
                path,
                method=method,
                json={},
                headers={"Authorization": f"Bearer {self.member_token}"},
            )
            self.assertEqual(res_member.status_code, 403, f"{method} {path} should forbid non-admin")

    def test_public_get_pairings_returns_enriched_rounds_and_hides_emails(self):
        def handler(sql, params):
            s = " ".join(sql.split())
            if "FROM events WHERE id" in s:
                cols = [("id",), ("title",), ("event_type",), ("short_description",), ("event_date",), ("event_end_date",), ("event_time",), ("location",), ("format",)]
                return [(19, "SCC", "Tournament", "", date(2026, 12, 27), date(2026, 12, 28), "TBA", "", "")], cols, 1
            if "FROM tournament_configs WHERE event_id" in s:
                cols = [("id",), ("event_id",), ("system_type",), ("total_rounds",), ("current_round",), ("initial_color",), ("status",)]
                return [(1, 19, "fide_dutch", 5, 1, "W", "ongoing")], cols, 1
            if "FROM tournament_players" in s:
                cols = [("id",), ("event_id",), ("user_id",), ("name",), ("roll_no",), ("chess_username",), ("rating",), ("fide_id",), ("title",), ("seed_no",), ("is_active",)]
                return [
                    (101, 19, 10, "Aarav Mehta", "230011", "aarav_m", 1850, "", "", 1, True),
                    (102, 19, 11, "Riya Sharma", "240102", "riya_s", 1620, "", "", 2, True),
                ], cols, 2
            if "FROM tournament_rounds" in s:
                return [(1, "paired", datetime(2026, 12, 27, 10, 0), None)], [], 1
            if "FROM tournament_pairings" in s:
                cols = [("id",), ("round_number",), ("board_number",), ("white_player_id",), ("black_player_id",), ("result",), ("is_bye",), ("notes",)]
                return [(1001, 1, 1, 101, 102, "*", False, "")], cols, 1
            return [], [], 0

        with patch("routes.pairings.get_db_connection", return_value=FakeConnection(handler)):
            res = self.client.get("/api/events/19/pairings")

        self.assertEqual(res.status_code, 200)
        body = res.get_json()
        self.assertEqual(body["event"]["title"], "SCC")
        self.assertEqual(body["config"]["current_round"], 1)
        self.assertEqual(len(body["rounds"]), 1)
        board = body["rounds"][0]["pairings"][0]
        self.assertEqual(board["white"]["name"], "Aarav Mehta")
        self.assertEqual(board["black"]["name"], "Riya Sharma")
        self.assertNotIn("email", board["white"])
        self.assertNotIn("email", body["players"][0])

    def test_public_get_pairings_auto_syncs_registrations_before_round_one(self):
        synced_calls = []

        def handler(sql, params):
            s = " ".join(sql.split())
            if "FROM events WHERE id" in s:
                cols = [("id",), ("title",), ("event_type",), ("short_description",), ("event_date",), ("event_end_date",), ("event_time",), ("location",), ("format",)]
                return [(22, "temp", "Tournament", "", date(2026, 12, 27), None, "TBA", "", "")], cols, 1
            if "FROM tournament_configs WHERE event_id" in s:
                cols = [("id",), ("event_id",), ("system_type",), ("total_rounds",), ("current_round",), ("initial_color",), ("status",)]
                return [(1, 22, "fide_dutch", 5, 0, "W", "setup")], cols, 1
            if "FROM tournament_rounds" in s:
                return [], [], 0
            if "FROM tournament_pairings" in s:
                return [], [], 0
            if "FROM tournament_players" in s:
                cols = [("id",), ("event_id",), ("user_id",), ("name",), ("roll_no",), ("chess_username",), ("rating",), ("fide_id",), ("title",), ("seed_no",), ("is_active",)]
                if synced_calls:
                    return [(201, 22, 5, "Registered User", "230001", "reg_chess", 0, "", "", 1, True)], cols, 1
                return [], cols, 0
            return [], [], 0

        def fake_sync(cur, event_id, title):
            synced_calls.append((event_id, title))
            return (1, 0, 1)

        with patch("routes.pairings.get_db_connection", return_value=FakeConnection(handler)), \
             patch("routes.pairings._sync_players_from_registrations", side_effect=fake_sync):
            res = self.client.get("/api/events/22/pairings")

        self.assertEqual(res.status_code, 200)
        self.assertEqual(synced_calls, [(22, "temp")])
        body = res.get_json()
        self.assertEqual(len(body["players"]), 1)
        self.assertEqual(body["players"][0]["name"], "Registered User")


if __name__ == "__main__":
    unittest.main()
