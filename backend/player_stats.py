import json
from datetime import date, datetime
from typing import Dict, List, Optional, Tuple

from fide_pairing import PlayerRecord, compute_standings


def _rows_as_dicts(cur) -> List[dict]:
    rows = cur.fetchall()
    if not rows:
        return []
    if isinstance(rows[0], dict):
        return [dict(r) for r in rows]
    cols = [col[0] for col in (cur.description or [])]
    return [dict(zip(cols, r)) for r in rows]


def _iso_date(value) -> Optional[str]:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.date().isoformat()
    if isinstance(value, date):
        return value.isoformat()
    raw = str(value).strip()
    return raw[:10] if len(raw) >= 10 else (raw or None)


def _to_date_obj(value) -> Optional[date]:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    raw = str(value).strip()[:10]
    try:
        return date.fromisoformat(raw)
    except ValueError:
        return None


def _table_exists(cur, table_name: str) -> bool:
    try:
        cur.execute("SELECT to_regclass(%s) IS NOT NULL AS exists_flag", (table_name,))
        row = cur.fetchone()
        if not row:
            return False
        if isinstance(row, dict):
            return bool(row.get("exists_flag"))
        return bool(row[0])
    except Exception:
        return False


def _match_standings_entry(standings_json: Optional[str], user_name: str, roll_no: str) -> Tuple[Optional[int], Optional[float], int]:
    if not standings_json:
        return None, None, 0
    try:
        parsed = json.loads(standings_json)
    except (TypeError, ValueError):
        return None, None, 0
    if not isinstance(parsed, list):
        return None, None, 0

    clean_roll = (roll_no or "").strip().lower()
    clean_name = (user_name or "").strip().lower()
    total_players = len(parsed)

    for idx, entry in enumerate(parsed, start=1):
        if not isinstance(entry, dict):
            continue
        e_roll = str(entry.get("roll_no") or "").strip().lower()
        e_name = str(entry.get("name") or "").strip().lower()
        roll_match = bool(clean_roll and clean_roll != "xxxxxx" and e_roll == clean_roll)
        name_match = bool(clean_name and e_name == clean_name)
        if roll_match or name_match:
            try:
                rank_val = int(entry.get("rank") or idx)
            except (TypeError, ValueError):
                rank_val = idx
            try:
                score_val = float(entry["score"]) if entry.get("score") not in (None, "") else None
            except (TypeError, ValueError):
                score_val = None
            return rank_val, score_val, total_players

    return None, None, total_players


def compute_player_profile_stats(cur, user_row: dict) -> dict:
    """Compute rating progression, W/L/D stats, and past IITK tournament history for a user."""
    user_id = user_row.get("id")
    primary_email = (user_row.get("email") or "").strip().lower()
    secondary_email = (user_row.get("secondary_email") or "").strip().lower()
    user_emails = [e for e in dict.fromkeys([primary_email, secondary_email]) if e]
    user_name = (user_row.get("name") or "").strip()
    roll_no = (user_row.get("roll_no") or user_row.get("rollno") or "").strip()

    current_rating_raw = float(user_row["iitk_rating"] if user_row.get("iitk_rating") is not None else 1000.0)
    rd_val = float(user_row["iitk_rd"] if user_row.get("iitk_rd") is not None else 350.0)
    current_rating = int(round(current_rating_raw))
    is_provisional = rd_val > 110.0

    # 1. Rating progression from tournament_rating_history
    rating_rows = []
    if user_id is not None:
        cur.execute(
            """
            SELECT trh.event_id, e.title, e.event_date, e.event_end_date, e.event_type, e.format,
                   trh.rating_before, trh.rating_after, trh.games_played, trh.score, trh.applied_at
            FROM tournament_rating_history trh
            JOIN events e ON e.id = trh.event_id
            WHERE trh.user_id = %s
            ORDER BY COALESCE(e.event_end_date, e.event_date) ASC, trh.applied_at ASC, trh.id ASC
            """,
            (user_id,),
        )
        rating_rows = _rows_as_dicts(cur)

    history_by_event: Dict[int, dict] = {}
    rating_progression: List[dict] = []

    peak_rating = current_rating
    peak_event_title: Optional[str] = None
    peak_date: Optional[str] = None

    if rating_rows:
        first_row = rating_rows[0]
        start_rating = int(round(float(first_row["rating_before"])))
        start_date = (
            _iso_date(first_row.get("event_date"))
            or _iso_date(first_row.get("event_end_date"))
            or _iso_date(first_row.get("applied_at"))
        )
        rating_progression.append(
            {
                "event_id": None,
                "title": "Starting Rating",
                "date": start_date,
                "rating": start_rating,
                "rating_before": start_rating,
                "delta": 0,
                "games_played": 0,
                "score": None,
                "is_baseline": True,
            }
        )

        best_val = start_rating
        peak_event_title = "Starting Rating"
        peak_date = start_date

        for row in rating_rows:
            r_before = int(round(float(row["rating_before"])))
            r_after = int(round(float(row["rating_after"])))
            delta = r_after - r_before
            point_date = (
                _iso_date(row.get("event_end_date"))
                or _iso_date(row.get("event_date"))
                or _iso_date(row.get("applied_at"))
            )
            ev_id = int(row["event_id"])
            history_by_event[ev_id] = {
                "event_id": ev_id,
                "title": row["title"],
                "event_date": _iso_date(row.get("event_date")),
                "event_end_date": _iso_date(row.get("event_end_date")),
                "event_type": row.get("event_type"),
                "format": row.get("format"),
                "rating_before": r_before,
                "rating_after": r_after,
                "rating_delta": delta,
                "games_played": int(row.get("games_played") or 0),
                "score": float(row["score"]) if row.get("score") is not None else None,
                "point_date": point_date,
            }
            rating_progression.append(
                {
                    "event_id": ev_id,
                    "title": row["title"],
                    "date": point_date,
                    "rating": r_after,
                    "rating_before": r_before,
                    "delta": delta,
                    "games_played": int(row.get("games_played") or 0),
                    "score": float(row["score"]) if row.get("score") is not None else None,
                    "is_baseline": False,
                }
            )
            if r_after >= best_val:
                best_val = r_after
                peak_event_title = row["title"]
                peak_date = point_date

        if current_rating > best_val:
            peak_rating = current_rating
            peak_event_title = "Current"
            peak_date = None
        else:
            peak_rating = best_val

    # 2. Match tournament_players rows for W/L/D stats & pairing-backed tournaments
    tp_rows: List[dict] = []
    if user_id is not None and user_emails:
        cur.execute(
            """
            SELECT tp.id AS tp_id, tp.event_id, tp.user_id, tp.seed_no,
                   e.title, e.event_date, e.event_end_date, e.event_type, e.format,
                   tc.status AS tournament_status,
                   COALESCE(tc.ratings_applied, FALSE) AS ratings_applied
            FROM tournament_players tp
            JOIN events e ON e.id = tp.event_id
            LEFT JOIN tournament_configs tc ON tc.event_id = e.id
            WHERE tp.user_id = %s
               OR (tp.user_id IS NULL AND tp.email <> '' AND LOWER(tp.email) = ANY(%s))
            ORDER BY COALESCE(e.event_end_date, e.event_date) DESC, e.id DESC,
                     CASE WHEN tp.user_id = %s THEN 0 ELSE 1 END, tp.id ASC
            """,
            (user_id, user_emails, user_id),
        )
        tp_rows = _rows_as_dicts(cur)
    elif user_id is not None:
        cur.execute(
            """
            SELECT tp.id AS tp_id, tp.event_id, tp.user_id, tp.seed_no,
                   e.title, e.event_date, e.event_end_date, e.event_type, e.format,
                   tc.status AS tournament_status,
                   COALESCE(tc.ratings_applied, FALSE) AS ratings_applied
            FROM tournament_players tp
            JOIN events e ON e.id = tp.event_id
            LEFT JOIN tournament_configs tc ON tc.event_id = e.id
            WHERE tp.user_id = %s
            ORDER BY COALESCE(e.event_end_date, e.event_date) DESC, e.id DESC, tp.id ASC
            """,
            (user_id,),
        )
        tp_rows = _rows_as_dicts(cur)
    elif user_emails:
        cur.execute(
            """
            SELECT tp.id AS tp_id, tp.event_id, tp.user_id, tp.seed_no,
                   e.title, e.event_date, e.event_end_date, e.event_type, e.format,
                   tc.status AS tournament_status,
                   COALESCE(tc.ratings_applied, FALSE) AS ratings_applied
            FROM tournament_players tp
            JOIN events e ON e.id = tp.event_id
            LEFT JOIN tournament_configs tc ON tc.event_id = e.id
            WHERE tp.email <> '' AND LOWER(tp.email) = ANY(%s)
            ORDER BY COALESCE(e.event_end_date, e.event_date) DESC, e.id DESC, tp.id ASC
            """,
            (user_emails,),
        )
        tp_rows = _rows_as_dicts(cur)

    # Deduplicate by event_id keeping best priority row
    tp_by_event: Dict[int, dict] = {}
    for row in tp_rows:
        ev_id = int(row["event_id"])
        if ev_id not in tp_by_event:
            tp_by_event[ev_id] = row

    tp_ids = [int(r["tp_id"]) for r in tp_by_event.values()]

    total_wins = 0
    total_losses = 0
    total_draws = 0
    per_event_record: Dict[int, dict] = {}

    if tp_ids:
        cur.execute(
            """
            SELECT event_id, round_number, white_player_id, black_player_id, result, is_bye
            FROM tournament_pairings
            WHERE white_player_id = ANY(%s) OR black_player_id = ANY(%s)
            ORDER BY event_id ASC, round_number ASC
            """,
            (tp_ids, tp_ids),
        )
        for p_row in _rows_as_dicts(cur):
            ev_id = int(p_row["event_id"])
            my_tp_id = tp_by_event[ev_id]["tp_id"] if ev_id in tp_by_event else None
            if my_tp_id is None:
                continue
            stats = per_event_record.setdefault(
                ev_id,
                {"wins": 0, "losses": 0, "draws": 0, "games_played": 0, "byes": 0, "points": 0.0, "total_rounds_paired": 0},
            )
            stats["total_rounds_paired"] += 1

            res = (p_row.get("result") or "*").strip()
            is_bye = bool(p_row.get("is_bye")) or p_row.get("black_player_id") is None

            if is_bye or res in ("BYE", "HALF_BYE", "ZERO_BYE"):
                if res == "BYE":
                    stats["byes"] += 1
                    stats["points"] += 1.0
                elif res == "HALF_BYE":
                    stats["byes"] += 1
                    stats["points"] += 0.5
                elif res == "ZERO_BYE":
                    stats["byes"] += 1
                continue

            if res == "1-0":
                stats["games_played"] += 1
                if p_row["white_player_id"] == my_tp_id:
                    stats["wins"] += 1
                    stats["points"] += 1.0
                    total_wins += 1
                elif p_row["black_player_id"] == my_tp_id:
                    stats["losses"] += 1
                    total_losses += 1
            elif res == "0-1":
                stats["games_played"] += 1
                if p_row["black_player_id"] == my_tp_id:
                    stats["wins"] += 1
                    stats["points"] += 1.0
                    total_wins += 1
                elif p_row["white_player_id"] == my_tp_id:
                    stats["losses"] += 1
                    total_losses += 1
            elif res == "1/2-1/2":
                stats["games_played"] += 1
                stats["draws"] += 1
                stats["points"] += 0.5
                total_draws += 1
            elif res == "1-0F":
                if p_row["white_player_id"] == my_tp_id:
                    stats["points"] += 1.0
            elif res == "0-1F":
                if p_row["black_player_id"] == my_tp_id:
                    stats["points"] += 1.0

    # 3. Assemble past tournaments list
    today = date.today()
    tournament_history: List[dict] = []
    seen_event_ids = set()

    for ev_id, tp_info in tp_by_event.items():
        ev_closing = _to_date_obj(tp_info.get("event_end_date")) or _to_date_obj(tp_info.get("event_date"))
        is_past_or_completed = (
            tp_info.get("tournament_status") == "completed"
            or bool(tp_info.get("ratings_applied"))
            or ev_id in history_by_event
            or (ev_closing is not None and ev_closing < today)
        )
        if not is_past_or_completed:
            continue

        seen_event_ids.add(ev_id)
        rec = per_event_record.get(
            ev_id,
            {"wins": 0, "losses": 0, "draws": 0, "games_played": 0, "byes": 0, "points": 0.0, "total_rounds_paired": 0},
        )
        r_hist = history_by_event.get(ev_id)

        rank = None
        total_players = 0
        has_pairings = False
        score_val = rec["points"] if rec["total_rounds_paired"] > 0 else (r_hist["score"] if r_hist else None)

        if rec["total_rounds_paired"] > 0:
            has_pairings = True
            cur.execute(
                """
                SELECT id, name, roll_no, chess_username, rating, title, seed_no, is_active
                FROM tournament_players
                WHERE event_id = %s
                ORDER BY CASE WHEN seed_no > 0 THEN 0 ELSE 1 END, seed_no ASC, rating DESC, name ASC, id ASC
                """,
                (ev_id,),
            )
            ev_players = _rows_as_dicts(cur)
            cur.execute(
                """
                SELECT round_number, board_number, white_player_id, black_player_id, result, is_bye
                FROM tournament_pairings
                WHERE event_id = %s
                ORDER BY round_number ASC, board_number ASC
                """,
                (ev_id,),
            )
            ev_pairings = _rows_as_dicts(cur)
            if ev_players and ev_pairings:
                records = [
                    PlayerRecord(
                        id=int(p["id"]),
                        name=p["name"],
                        roll_no=p.get("roll_no") or "",
                        chess_username=p.get("chess_username") or "",
                        rating=int(p.get("rating") or 0),
                        title=p.get("title") or "",
                        seed_no=int(p.get("seed_no") or 0),
                        is_active=bool(p.get("is_active", True)),
                    )
                    for p in ev_players
                ]
                standings = compute_standings(records, ev_pairings)
                total_players = len(standings)
                my_tp_id = int(tp_info["tp_id"])
                for st_row in standings:
                    if st_row["player_id"] == my_tp_id:
                        rank = st_row["rank"]
                        score_val = st_row["points"]
                        break

        tournament_history.append(
            {
                "event_id": ev_id,
                "title": tp_info["title"],
                "event_date": _iso_date(tp_info.get("event_date")),
                "event_end_date": _iso_date(tp_info.get("event_end_date")),
                "event_type": tp_info.get("event_type"),
                "format": tp_info.get("format"),
                "rank": rank,
                "total_players": total_players,
                "score": score_val,
                "wins": rec["wins"],
                "losses": rec["losses"],
                "draws": rec["draws"],
                "games_played": rec["games_played"] or (r_hist["games_played"] if r_hist else 0),
                "rating_before": r_hist["rating_before"] if r_hist else None,
                "rating_after": r_hist["rating_after"] if r_hist else None,
                "rating_delta": r_hist["rating_delta"] if r_hist else None,
                "has_pairings": has_pairings,
            }
        )

    # Include any rating history entries not already in tp_by_event
    for ev_id, r_hist in history_by_event.items():
        if ev_id in seen_event_ids:
            continue
        seen_event_ids.add(ev_id)
        tournament_history.append(
            {
                "event_id": ev_id,
                "title": r_hist["title"],
                "event_date": r_hist["event_date"],
                "event_end_date": r_hist["event_end_date"],
                "event_type": r_hist["event_type"],
                "format": r_hist["format"],
                "rank": None,
                "total_players": 0,
                "score": r_hist["score"],
                "wins": 0,
                "losses": 0,
                "draws": 0,
                "games_played": r_hist["games_played"],
                "rating_before": r_hist["rating_before"],
                "rating_after": r_hist["rating_after"],
                "rating_delta": r_hist["rating_delta"],
                "has_pairings": False,
            }
        )

    # 4. Also include past events where user registered before pairings existed
    has_standings_tbl = _table_exists(cur, "public.event_standings")
    past_registered_rows: List[dict] = []
    if user_id is not None and user_emails:
        cur.execute(
            """
            SELECT DISTINCT e.id AS event_id, e.title, e.event_date, e.event_end_date, e.event_type, e.format
            FROM event_registrations er
            JOIN events e ON e.id = er.event_id
            WHERE (er.user_id = %s OR (er.email <> '' AND LOWER(er.email) = ANY(%s)))
              AND COALESCE(e.event_end_date, e.event_date) < CURRENT_DATE
            """,
            (user_id, user_emails),
        )
        past_registered_rows = _rows_as_dicts(cur)
    elif user_id is not None:
        cur.execute(
            """
            SELECT DISTINCT e.id AS event_id, e.title, e.event_date, e.event_end_date, e.event_type, e.format
            FROM event_registrations er
            JOIN events e ON e.id = er.event_id
            WHERE er.user_id = %s
              AND COALESCE(e.event_end_date, e.event_date) < CURRENT_DATE
            """,
            (user_id,),
        )
        past_registered_rows = _rows_as_dicts(cur)

    def _append_past_registered_event(ev_row: dict):
        ev_id = int(ev_row["event_id"])
        if ev_id in seen_event_ids:
            return
        seen_event_ids.add(ev_id)
        rank = None
        score_val = None
        total_players = 0
        if has_standings_tbl:
            cur.execute("SELECT standings_json FROM event_standings WHERE event_id = %s", (ev_id,))
            st_row = cur.fetchone()
            if st_row:
                st_json = st_row.get("standings_json") if isinstance(st_row, dict) else st_row[0]
                rank, score_val, total_players = _match_standings_entry(st_json, user_name, roll_no)

        tournament_history.append(
            {
                "event_id": ev_id,
                "title": ev_row["title"],
                "event_date": _iso_date(ev_row.get("event_date")),
                "event_end_date": _iso_date(ev_row.get("event_end_date")),
                "event_type": ev_row.get("event_type"),
                "format": ev_row.get("format"),
                "rank": rank,
                "total_players": total_players,
                "score": score_val,
                "wins": 0,
                "losses": 0,
                "draws": 0,
                "games_played": 0,
                "rating_before": None,
                "rating_after": None,
                "rating_delta": None,
                "has_pairings": False,
            }
        )

    for reg_ev in past_registered_rows:
        _append_past_registered_event(reg_ev)

    # Check legacy entry tables for older past events
    if user_emails:
        for tbl in ("grandSwissEntries", "lolEntries", "fclEntries"):
            if not _table_exists(cur, f'public."{tbl}"'):
                continue
            cur.execute(
                f"""
                SELECT DISTINCT e.id AS event_id, e.title, e.event_date, e.event_end_date, e.event_type, e.format
                FROM "{tbl}" t
                JOIN events e ON e.id = t.event_id
                WHERE t.email <> '' AND LOWER(t.email) = ANY(%s)
                  AND COALESCE(e.event_end_date, e.event_date) < CURRENT_DATE
                """,
                (user_emails,),
            )
            for leg_ev in _rows_as_dicts(cur):
                _append_past_registered_event(leg_ev)

    tournament_history.sort(
        key=lambda item: (item.get("event_end_date") or item.get("event_date") or "", item["event_id"]),
        reverse=True,
    )

    total_games = total_wins + total_losses + total_draws
    win_rate = round((total_wins / total_games) * 100.0, 1) if total_games > 0 else 0.0

    return {
        "current_rating": current_rating,
        "is_provisional": is_provisional,
        "peak_rating": peak_rating,
        "peak_event_title": peak_event_title,
        "peak_date": peak_date,
        "wins": total_wins,
        "losses": total_losses,
        "draws": total_draws,
        "total_games": total_games,
        "win_rate": win_rate,
        "tournaments_count": len(tournament_history),
        "rating_progression": rating_progression,
        "tournament_history": tournament_history,
    }
