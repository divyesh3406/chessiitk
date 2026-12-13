import os
import sys
import unittest
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

os.environ.setdefault("JWT_SECRET", "test-secret-key-for-event-deadline-suite-32b")

from flask import Flask
from flask_jwt_extended import JWTManager, create_access_token
from routes.events import events_bp, is_deadline_passed, parse_registration_deadline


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

    def cursor(self):
        return FakeCursor(self.handler)

    def commit(self):
        self.committed = True

    def rollback(self):
        pass

    def close(self):
        pass


class EventDeadlineTests(unittest.TestCase):
    def setUp(self):
        self.app = Flask(__name__)
        self.app.config["JWT_SECRET_KEY"] = os.environ["JWT_SECRET"]
        JWTManager(self.app)
        self.app.register_blueprint(events_bp)
        self.client = self.app.test_client()

        with self.app.app_context():
            self.member_token = create_access_token(
                identity="player@iitk.ac.in",
                additional_claims={"role": "member", "is_admin": False, "user_id": 2},
            )
            self.admin_token = create_access_token(
                identity="sec@iitk.ac.in",
                additional_claims={"role": "secretary", "is_admin": True, "user_id": 1},
            )

    def test_parse_registration_deadline(self):
        self.assertEqual(parse_registration_deadline(None), (None, None))
        self.assertEqual(parse_registration_deadline("   "), (None, None))

        bad_type_val, bad_type_err = parse_registration_deadline(12345)
        self.assertIsNone(bad_type_val)
        self.assertEqual(bad_type_err, "Invalid registration deadline format.")

        bad_iso_val, bad_iso_err = parse_registration_deadline("not-a-timestamp")
        self.assertIsNone(bad_iso_val)
        self.assertEqual(bad_iso_err, "Registration deadline must be a valid ISO timestamp.")

        parsed_z, err_z = parse_registration_deadline("2026-12-27T18:30:00Z")
        self.assertIsNone(err_z)
        self.assertEqual(parsed_z, datetime(2026, 12, 27, 18, 30, tzinfo=timezone.utc))

        parsed_naive, err_naive = parse_registration_deadline("2026-12-27T18:30:00")
        self.assertIsNone(err_naive)
        self.assertEqual(parsed_naive.tzinfo, timezone.utc)

    def test_is_deadline_passed(self):
        now = datetime.now(timezone.utc)
        self.assertFalse(is_deadline_passed(None))
        self.assertFalse(is_deadline_passed(now + timedelta(hours=2)))
        self.assertTrue(is_deadline_passed(now - timedelta(seconds=5)))
        self.assertTrue(is_deadline_passed((now - timedelta(minutes=1)).replace(tzinfo=None)))
        self.assertFalse(is_deadline_passed((now + timedelta(minutes=5)).replace(tzinfo=None)))

    def test_create_event_persists_or_validates_deadline(self):
        captured = []

        def handler(sql, params):
            captured.append((sql, params))
            return [], [], 1

        with patch("routes.events.get_db_connection", return_value=FakeConnection(handler)):
            res_ok = self.client.post(
                "/api/events",
                headers={"Authorization": f"Bearer {self.admin_token}"},
                json={
                    "title": "Winter Rapid",
                    "event_type": "Tournament",
                    "event_date": "2027-01-15",
                    "event_time": "10:00 AM",
                    "registration_deadline": "2027-01-14T23:59:00Z",
                },
            )
            self.assertEqual(res_ok.status_code, 201)
            self.assertEqual(
                captured[-1][1][-1],
                datetime(2027, 1, 14, 23, 59, tzinfo=timezone.utc),
            )

            res_indefinite = self.client.post(
                "/api/events",
                headers={"Authorization": f"Bearer {self.admin_token}"},
                json={
                    "title": "Open Blitz",
                    "event_type": "Tournament",
                    "event_date": "2027-01-20",
                    "event_time": "05:00 PM",
                    "registration_deadline": None,
                },
            )
            self.assertEqual(res_indefinite.status_code, 201)
            self.assertIsNone(captured[-1][1][-1])

            res_bad = self.client.post(
                "/api/events",
                headers={"Authorization": f"Bearer {self.admin_token}"},
                json={
                    "title": "Bad Deadline",
                    "event_type": "Tournament",
                    "event_date": "2027-01-20",
                    "event_time": "05:00 PM",
                    "registration_deadline": "invalid-date",
                },
            )
            self.assertEqual(res_bad.status_code, 400)

    def test_update_event_deadline_auth_and_persistence(self):
        res_anon = self.client.put("/api/events/42/deadline", json={"registration_deadline": None})
        self.assertIn(res_anon.status_code, (401, 403))

        res_member = self.client.put(
            "/api/events/42/deadline",
            headers={"Authorization": f"Bearer {self.member_token}"},
            json={"registration_deadline": None},
        )
        self.assertEqual(res_member.status_code, 403)

        recorded = []

        def handler_found(sql, params):
            recorded.append(params)
            return [], [], 1

        with patch("routes.events.get_db_connection", return_value=FakeConnection(handler_found)):
            res_set = self.client.put(
                "/api/events/42/deadline",
                headers={"Authorization": f"Bearer {self.admin_token}"},
                json={"registration_deadline": "2027-02-01T12:00:00Z"},
            )
            self.assertEqual(res_set.status_code, 200)
            self.assertEqual(res_set.get_json()["registration_deadline"], "2027-02-01T12:00:00+00:00")
            self.assertEqual(recorded[-1], (datetime(2027, 2, 1, 12, 0, tzinfo=timezone.utc), 42))

            res_clear = self.client.patch(
                "/api/events/42/deadline",
                headers={"Authorization": f"Bearer {self.admin_token}"},
                json={"registration_deadline": ""},
            )
            self.assertEqual(res_clear.status_code, 200)
            self.assertIsNone(res_clear.get_json()["registration_deadline"])
            self.assertEqual(recorded[-1], (None, 42))

            res_invalid = self.client.put(
                "/api/events/42/deadline",
                headers={"Authorization": f"Bearer {self.admin_token}"},
                json={"registration_deadline": "not-iso"},
            )
            self.assertEqual(res_invalid.status_code, 400)

        with patch("routes.events.get_db_connection", return_value=FakeConnection(lambda sql, p: ([], [], 0))):
            res_missing = self.client.put(
                "/api/events/999/deadline",
                headers={"Authorization": f"Bearer {self.admin_token}"},
                json={"registration_deadline": None},
            )
            self.assertEqual(res_missing.status_code, 404)

    def test_register_for_event_enforces_deadline(self):
        future_event_date = date.today() + timedelta(days=10)
        past_deadline = datetime.now(timezone.utc) - timedelta(minutes=10)
        future_deadline = datetime.now(timezone.utc) + timedelta(days=2)

        def make_handler(deadline_value):
            def handler(sql, params):
                normalized = " ".join(sql.split())
                if "FROM events WHERE id" in normalized:
                    return [(15, future_event_date, future_event_date, "Institute Open", deadline_value)], [], 1
                if "FROM users WHERE LOWER(email)" in normalized:
                    return [(2, "player@iitk.ac.in", "Test Player", "240001", "9876543210", "player_chess")], [], 1
                if "INSERT INTO event_registrations" in normalized:
                    return [(101,)], [], 1
                return [], [], 0

            return handler

        # 1. Expired deadline rejects registration
        with (
            patch("routes.events.get_db_connection", return_value=FakeConnection(make_handler(past_deadline))),
            patch("routes.events.sync_single_registrant_to_pairings"),
        ):
            res_expired = self.client.post(
                "/api/events/15/registrations",
                headers={"Authorization": f"Bearer {self.member_token}"},
                json={"remarks": "Ready"},
            )
            self.assertEqual(res_expired.status_code, 400)
            self.assertEqual(res_expired.get_json()["error"], "Registration deadline has passed.")

        # 2. Indefinite (None) deadline allows registration
        with (
            patch("routes.events.get_db_connection", return_value=FakeConnection(make_handler(None))),
            patch("routes.events.sync_single_registrant_to_pairings"),
        ):
            res_open = self.client.post(
                "/api/events/15/registrations",
                headers={"Authorization": f"Bearer {self.member_token}"},
                json={"remarks": "Ready"},
            )
            self.assertEqual(res_open.status_code, 201)

        # 3. Future deadline (reopened/extended) allows registration
        with (
            patch("routes.events.get_db_connection", return_value=FakeConnection(make_handler(future_deadline))),
            patch("routes.events.sync_single_registrant_to_pairings"),
        ):
            res_reopened = self.client.post(
                "/api/events/15/registrations",
                headers={"Authorization": f"Bearer {self.member_token}"},
                json={"remarks": "Ready"},
            )
            self.assertEqual(res_reopened.status_code, 201)


if __name__ == "__main__":
    unittest.main()
