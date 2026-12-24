import json
from flask import Blueprint, jsonify, request
from flask_jwt_extended import get_jwt, get_jwt_identity, jwt_required

from config.db import get_db_connection
from fide_pairing import (
    PairingError,
    PlayerRecord,
    compute_player_states,
    compute_standings,
    generate_fide_pairings,
    normalize_title,
    seed_players,
)
from rating_recalc import apply_glicko2_ratings_for_event

pairings_bp = Blueprint("pairings", __name__)

VALID_RESULTS = {"*", "1-0", "0-1", "1/2-1/2", "1-0F", "0-1F", "0-0F", "BYE", "HALF_BYE", "ZERO_BYE"}
VALID_BOARD_RESULTS = {"*", "1-0", "0-1", "1/2-1/2", "1-0F", "0-1F", "0-0F"}
VALID_BYE_RESULTS = {"BYE", "HALF_BYE", "ZERO_BYE"}


def verify_admin_privileges():
    claims = get_jwt() or {}
    return bool(claims.get("is_admin")) or claims.get("role") in ("admin", "secretary")


def log_admin_action(email, action, details):
    conn = None
    try:
        conn = get_db_connection()
        with conn.cursor() as cur:
            cur.execute(
                "INSERT INTO admin_logs (admin_email, action, details) VALUES (%s, %s, %s)",
                (email, action, details),
            )
            conn.commit()
    except Exception as exc:
        print(f"Failed to log admin action: {exc}")
    finally:
        if conn:
            conn.close()


def _fetch_event(cur, event_id):
    cur.execute(
        """
        SELECT id, title, event_type, short_description, event_date, event_end_date, event_time, location, format,
               COALESCE(is_rated, TRUE) AS is_rated
        FROM events WHERE id = %s
        """,
        (event_id,),
    )
    row = cur.fetchone()
    if not row:
        return None
    cols = [col[0] for col in cur.description]
    event = dict(zip(cols, row))
    if event.get("event_date"):
        event["event_date"] = event["event_date"].isoformat()
    if event.get("event_end_date"):
        event["event_end_date"] = event["event_end_date"].isoformat()
    return event


def _ensure_config(cur, event_id):
    cur.execute(
        """
        INSERT INTO tournament_configs (event_id)
        VALUES (%s)
        ON CONFLICT (event_id) DO NOTHING
        """,
        (event_id,),
    )
    cur.execute(
        """
        SELECT id, event_id, system_type, total_rounds, current_round, initial_color, status,
               COALESCE(ratings_applied, FALSE) AS ratings_applied
        FROM tournament_configs WHERE event_id = %s
        """,
        (event_id,),
    )
    row = cur.fetchone()
    cols = [col[0] for col in cur.description]
    return dict(zip(cols, row))


def _fetch_players(cur, event_id):
    cur.execute(
        """
        SELECT tp.id, tp.event_id, tp.user_id, tp.name, tp.roll_no, tp.chess_username,
               tp.rating, tp.fide_id, tp.title, tp.seed_no, tp.is_active,
               COALESCE(u.iitk_rd, 350.0) AS iitk_rd
        FROM tournament_players tp
        LEFT JOIN users u ON u.id = tp.user_id
        WHERE tp.event_id = %s
        ORDER BY CASE WHEN tp.seed_no > 0 THEN 0 ELSE 1 END, tp.seed_no ASC, tp.rating DESC, tp.name ASC, tp.id ASC
        """,
        (event_id,),
    )
    cols = [col[0] for col in cur.description]
    return [dict(zip(cols, r)) for r in cur.fetchall()]


def _to_player_records(player_dicts):
    return [
        PlayerRecord(
            id=p["id"],
            name=p["name"],
            roll_no=p.get("roll_no") or "",
            chess_username=p.get("chess_username") or "",
            rating=int(p.get("rating") or 0),
            title=p.get("title") or "",
            seed_no=int(p.get("seed_no") or 0),
            is_active=bool(p.get("is_active", True)),
        )
        for p in player_dicts
    ]


def _fetch_rounds_and_pairings(cur, event_id):
    cur.execute(
        """
        SELECT round_number, status, paired_at, completed_at
        FROM tournament_rounds
        WHERE event_id = %s
        ORDER BY round_number ASC
        """,
        (event_id,),
    )
    round_rows = cur.fetchall()
    rounds_meta = {}
    for r_num, status, paired_at, completed_at in round_rows:
        rounds_meta[r_num] = {
            "round_number": r_num,
            "status": status,
            "paired_at": paired_at.isoformat() if paired_at else None,
            "completed_at": completed_at.isoformat() if completed_at else None,
            "pairings": [],
        }

    cur.execute(
        """
        SELECT id, round_number, board_number, white_player_id, black_player_id, result, is_bye, notes
        FROM tournament_pairings
        WHERE event_id = %s
        ORDER BY round_number ASC, board_number ASC
        """,
        (event_id,),
    )
    cols = [col[0] for col in cur.description]
    raw_pairings = [dict(zip(cols, r)) for r in cur.fetchall()]
    return rounds_meta, raw_pairings


def _collect_event_registrations(cur, event_id, event_title):
    """Extract registrants from event_registrations and any event-linked legacy tables."""
    registrants = []
    seen_emails = set()

    cur.execute(
        """
        SELECT er.user_id, er.name, er.roll_no, er.email,
               COALESCE(u.chess_username, '') AS chess_username,
               ROUND(COALESCE(u.iitk_rating, 1000.0))::int AS iitk_rating
        FROM event_registrations er
        LEFT JOIN users u ON u.id = er.user_id
        WHERE er.event_id = %s
        ORDER BY er.created_at ASC, er.id ASC
        """,
        (event_id,),
    )
    for user_id, name, roll_no, email, chess_username, iitk_rating in cur.fetchall():
        email_key = (email or "").strip().lower()
        if email_key:
            seen_emails.add(email_key)
        registrants.append({
            "user_id": user_id,
            "name": (name or "").strip(),
            "roll_no": (roll_no or "").strip(),
            "email": (email or "").strip(),
            "chess_username": (chess_username or "").strip(),
            "rating": int(iitk_rating or 1000),
        })

    # Include legacy event-specific tables only when relevant to this event
    title_lower = (event_title or "").lower()
    legacy_tables = []
    if event_id == 18 or "swiss" in title_lower:
        legacy_tables.append("grandSwissEntries")
    if event_id == 7 or "league of legends" in title_lower:
        legacy_tables.append("lolEntries")
    if event_id == 8 or "fresher" in title_lower or "fcl" in title_lower:
        legacy_tables.append("fclEntries")

    for tbl in legacy_tables:
        try:
            cur.execute(
                f"""
                SELECT u.id AS user_id, t.name, t.roll_no, t.email, t.chess_username,
                       ROUND(COALESCE(u.iitk_rating, 1000.0))::int AS iitk_rating
                FROM "{tbl}" t
                LEFT JOIN users u ON LOWER(u.email) = LOWER(t.email)
                WHERE t.event_id = %s
                ORDER BY t.created_at ASC, t.id ASC
                """,
                (event_id,),
            )
            for user_id, name, roll_no, email, chess_username, iitk_rating in cur.fetchall():
                email_key = (email or "").strip().lower()
                if email_key and email_key in seen_emails:
                    continue
                if email_key:
                    seen_emails.add(email_key)
                registrants.append({
                    "user_id": user_id,
                    "name": (name or "").strip(),
                    "roll_no": (roll_no or "").strip(),
                    "email": (email or "").strip(),
                    "chess_username": (chess_username or "").strip(),
                    "rating": int(iitk_rating or 1000),
                })
        except Exception:
            # Table might not exist in minimal setups
            pass

    return registrants


def _sync_players_from_registrations(cur, event_id, event_title):
    registrants = _collect_event_registrations(cur, event_id, event_title)
    cur.execute(
        """
        SELECT id, user_id, LOWER(email), name, roll_no, chess_username, seed_no, rating, title, is_active
        FROM tournament_players
        WHERE event_id = %s
        ORDER BY CASE WHEN seed_no > 0 THEN 0 ELSE 1 END, seed_no ASC, rating DESC, name ASC, id ASC
        """,
        (event_id,),
    )
    tp_rows = cur.fetchall()

    existing_by_user = {}
    existing_by_email = {}
    for pid, uid, email_l, name, roll_no, chess_username, seed_no, rating, title, is_active in tp_rows:
        info = {
            "id": pid,
            "name": name or "",
            "roll_no": roll_no or "",
            "chess_username": chess_username or "",
            "seed_no": int(seed_no or 0),
            "rating": int(rating or 0),
            "title": title or "",
            "is_active": bool(is_active),
        }
        if uid is not None:
            existing_by_user[uid] = info
        if email_l:
            existing_by_email[email_l] = info

    to_update = []
    to_insert = []
    for reg in registrants:
        if not reg["name"]:
            continue
        uid = reg["user_id"]
        email_l = reg["email"].lower()
        existing = (
            existing_by_user.get(uid)
            if uid is not None and uid in existing_by_user
            else existing_by_email.get(email_l) if email_l else None
        )
        if existing:
            new_chess = reg["chess_username"] or existing["chess_username"]
            if (
                existing["name"] != reg["name"]
                or existing["roll_no"] != reg["roll_no"]
                or existing["chess_username"] != new_chess
            ):
                to_update.append((reg["name"], reg["roll_no"], reg["chess_username"], existing["id"]))
        else:
            to_insert.append((
                event_id,
                uid,
                reg["name"],
                reg["roll_no"],
                reg["email"],
                reg["chess_username"],
                reg.get("rating", 1000),
            ))

    if to_update:
        cur.executemany(
            """
            UPDATE tournament_players
            SET name = %s, roll_no = %s, chess_username = COALESCE(NULLIF(%s, ''), chess_username)
            WHERE id = %s
            """,
            to_update,
        )
    if to_insert:
        cur.executemany(
            """
            INSERT INTO tournament_players (event_id, user_id, name, roll_no, email, chess_username, rating)
            VALUES (%s, %s, %s, %s, %s, %s, %s)
            """,
            to_insert,
        )

    added_count = len(to_insert)
    updated_count = len(to_update)

    # Re-seed only when roster changed or unseeded players exist
    if added_count > 0 or updated_count > 0 or any(r[6] <= 0 for r in tp_rows):
        cur.execute("SELECT COUNT(*) FROM tournament_rounds WHERE event_id = %s", (event_id,))
        rounds_count = cur.fetchone()[0]
        players = _fetch_players(cur, event_id)
        seed_updates = []
        if rounds_count == 0 and players:
            seeded = seed_players(_to_player_records(players))
            existing_seeds = {p["id"]: int(p.get("seed_no") or 0) for p in players}
            for sp in seeded:
                if existing_seeds.get(sp.id) != sp.seed_no:
                    seed_updates.append((sp.seed_no, sp.id))
        else:
            max_seed = max((p["seed_no"] for p in players), default=0)
            for p in players:
                if not p["seed_no"]:
                    max_seed += 1
                    seed_updates.append((max_seed, p["id"]))
        if seed_updates:
            cur.executemany("UPDATE tournament_players SET seed_no = %s WHERE id = %s", seed_updates)

    return added_count, updated_count, len(registrants)


def sync_single_registrant_to_pairings(cur, event_id, user_id, name, roll_no, email, chess_username):
    """Ensure a newly registered participant is added to tournament_players for that event."""
    clean_name = (name or "").strip()
    if not clean_name:
        return
    clean_roll = (roll_no or "").strip()
    clean_email = (email or "").strip()
    clean_chess = (chess_username or "").strip()

    existing_id = None
    if user_id is not None:
        cur.execute(
            "SELECT id FROM tournament_players WHERE event_id = %s AND user_id = %s",
            (event_id, user_id),
        )
        row = cur.fetchone()
        if row:
            existing_id = row[0]

    if existing_id is None and clean_email:
        cur.execute(
            "SELECT id FROM tournament_players WHERE event_id = %s AND LOWER(email) = LOWER(%s)",
            (event_id, clean_email),
        )
        row = cur.fetchone()
        if row:
            existing_id = row[0]

    if existing_id is not None:
        cur.execute(
            """
            UPDATE tournament_players
            SET name = %s, roll_no = %s, chess_username = COALESCE(NULLIF(%s, ''), chess_username)
            WHERE id = %s
            """,
            (clean_name, clean_roll, clean_chess, existing_id),
        )
    else:
        initial_rating = 1000
        if user_id is not None:
            cur.execute("SELECT ROUND(COALESCE(iitk_rating, 1000.0))::int FROM users WHERE id = %s", (user_id,))
            u_rtg = cur.fetchone()
            if u_rtg:
                initial_rating = int(u_rtg[0])
        cur.execute(
            """
            INSERT INTO tournament_players (event_id, user_id, name, roll_no, email, chess_username, rating)
            VALUES (%s, %s, %s, %s, %s, %s, %s)
            """,
            (event_id, user_id, clean_name, clean_roll, clean_email, clean_chess, initial_rating),
        )

    cur.execute("SELECT COUNT(*) FROM tournament_rounds WHERE event_id = %s", (event_id,))
    rounds_count = cur.fetchone()[0]
    players = _fetch_players(cur, event_id)
    if rounds_count == 0 and players:
        for sp in seed_players(_to_player_records(players)):
            cur.execute("UPDATE tournament_players SET seed_no = %s WHERE id = %s", (sp.seed_no, sp.id))
    else:
        max_seed = max((p["seed_no"] for p in players), default=0)
        for p in players:
            if not p["seed_no"]:
                max_seed += 1
                cur.execute("UPDATE tournament_players SET seed_no = %s WHERE id = %s", (max_seed, p["id"]))


# --- PUBLIC READ ENDPOINT ---
@pairings_bp.route("/api/events/<int:event_id>/pairings", methods=["GET"])
def get_event_pairings(event_id):
    conn = None
    try:
        conn = get_db_connection()
        with conn.cursor() as cur:
            event = _fetch_event(cur, event_id)
            if not event:
                return jsonify({"error": "Event not found."}), 404

            cur.execute(
                """
                SELECT id, event_id, system_type, total_rounds, current_round, initial_color, status,
                       COALESCE(ratings_applied, FALSE) AS ratings_applied
                FROM tournament_configs WHERE event_id = %s
                """,
                (event_id,),
            )
            cfg_row = cur.fetchone()
            if cfg_row:
                cfg_cols = [col[0] for col in cur.description]
                config = dict(zip(cfg_cols, cfg_row))
            else:
                config = {
                    "event_id": event_id,
                    "system_type": "fide_dutch",
                    "total_rounds": 5,
                    "current_round": 0,
                    "initial_color": "W",
                    "status": "setup",
                    "ratings_applied": False,
                }

            rounds_meta, raw_pairings = _fetch_rounds_and_pairings(cur, event_id)

            # Before Round 1 is paired, automatically reflect all event registrations in the roster
            if not rounds_meta:
                added, updated, total_regs = _sync_players_from_registrations(cur, event_id, event["title"])
                if added > 0 or updated > 0:
                    conn.commit()
            else:
                total_regs = len(_collect_event_registrations(cur, event_id, event["title"]))

            players = _fetch_players(cur, event_id)
            player_records = _to_player_records(players)
            player_map = {p["id"]: p for p in players}

            # Enrich each round's pairings with player info and pre-round score
            for r_num in sorted(rounds_meta.keys()):
                prior_pairings = [p for p in raw_pairings if p["round_number"] < r_num]
                states_before = compute_player_states(player_records, prior_pairings)

                r_boards = [p for p in raw_pairings if p["round_number"] == r_num]
                enriched_boards = []
                for b in r_boards:
                    w_info = player_map.get(b["white_player_id"])
                    b_info = player_map.get(b["black_player_id"]) if b["black_player_id"] else None
                    w_score_before = states_before[b["white_player_id"]].score if b["white_player_id"] in states_before else 0.0
                    b_score_before = (
                        states_before[b["black_player_id"]].score
                        if b["black_player_id"] and b["black_player_id"] in states_before
                        else None
                    )
                    enriched_boards.append({
                        "id": b["id"],
                        "board_number": b["board_number"],
                        "result": b["result"],
                        "is_bye": b["is_bye"],
                        "notes": b["notes"],
                        "white": {
                            "id": w_info["id"],
                            "seed_no": w_info["seed_no"],
                            "name": w_info["name"],
                            "roll_no": w_info["roll_no"],
                            "rating": w_info["rating"],
                            "title": w_info["title"],
                            "score_before": round(w_score_before, 2),
                        } if w_info else None,
                        "black": {
                            "id": b_info["id"],
                            "seed_no": b_info["seed_no"],
                            "name": b_info["name"],
                            "roll_no": b_info["roll_no"],
                            "rating": b_info["rating"],
                            "title": b_info["title"],
                            "score_before": round(b_score_before, 2) if b_score_before is not None else 0.0,
                        } if b_info else None,
                    })
                rounds_meta[r_num]["pairings"] = enriched_boards

            standings = compute_standings(player_records, raw_pairings) if players else []
            # Map current points onto players list for roster view
            points_by_pid = {s["player_id"]: s["points"] for s in standings}
            for p in players:
                p["points"] = points_by_pid.get(p["id"], 0.0)

            rounds_list = [rounds_meta[k] for k in sorted(rounds_meta.keys())]

            published_winners = []
            if not event.get("is_rated", True):
                cur.execute("SELECT standings_json FROM event_standings WHERE event_id = %s", (event_id,))
                st_row = cur.fetchone()
                if st_row and isinstance(st_row[0], list):
                    published_winners = st_row[0]

            return jsonify({
                "event": event,
                "config": config,
                "players": players,
                "rounds": rounds_list,
                "standings": standings,
                "registration_count": total_regs,
                "published_winners": published_winners,
            }), 200
    except Exception as exc:
        print(f"Get Event Pairings Error: {exc}")
        return jsonify({"error": "Failed to fetch tournament pairings."}), 500
    finally:
        if conn:
            conn.close()


# --- ADMIN: REGISTRATION COUNT CHECK ---
@pairings_bp.route("/api/admin/events/<int:event_id>/pairings/registration-count", methods=["GET"])
@jwt_required()
def get_registration_count(event_id):
    if not verify_admin_privileges():
        return jsonify({"error": "Admin access required."}), 403

    conn = None
    try:
        conn = get_db_connection()
        with conn.cursor() as cur:
            event = _fetch_event(cur, event_id)
            if not event:
                return jsonify({"error": "Event not found."}), 404
            registrants = _collect_event_registrations(cur, event_id, event["title"])
            return jsonify({"registered_count": len(registrants)}), 200
    except Exception as exc:
        print(f"Registration Count Error: {exc}")
        return jsonify({"error": "Internal server error."}), 500
    finally:
        if conn:
            conn.close()


# --- ADMIN: UPDATE TOURNAMENT CONFIG ---
@pairings_bp.route("/api/admin/events/<int:event_id>/pairings/config", methods=["PUT"])
@jwt_required()
def update_pairing_config(event_id):
    if not verify_admin_privileges():
        return jsonify({"error": "Admin access required."}), 403

    data = request.get_json(silent=True) or {}
    total_rounds = data.get("total_rounds")
    initial_color = (data.get("initial_color") or "W").strip().upper()
    system_type = (data.get("system_type") or "fide_dutch").strip().lower()

    if initial_color not in ("W", "B"):
        return jsonify({"error": "Initial color must be 'W' or 'B'."}), 400
    if system_type not in ("fide_dutch",):
        return jsonify({"error": "Unsupported pairing system type."}), 400
    try:
        total_rounds = int(total_rounds)
        if not (1 <= total_rounds <= 20):
            raise ValueError()
    except (TypeError, ValueError):
        return jsonify({"error": "Total rounds must be between 1 and 20."}), 400

    admin_email = get_jwt_identity()
    conn = None
    try:
        conn = get_db_connection()
        with conn.cursor() as cur:
            event = _fetch_event(cur, event_id)
            if not event:
                return jsonify({"error": "Event not found."}), 404

            cfg = _ensure_config(cur, event_id)
            if total_rounds < cfg["current_round"]:
                return jsonify({"error": f"Total rounds cannot be less than current round ({cfg['current_round']})."}), 400

            new_status = cfg["status"]
            if cfg["current_round"] > 0:
                new_status = "completed" if cfg["current_round"] >= total_rounds else "ongoing"

            cur.execute(
                """
                UPDATE tournament_configs
                SET total_rounds = %s, initial_color = %s, system_type = %s, status = %s, updated_at = NOW()
                WHERE event_id = %s
                """,
                (total_rounds, initial_color, system_type, new_status, event_id),
            )
            conn.commit()
            log_admin_action(
                admin_email,
                "UPDATE_PAIRING_CONFIG",
                f"Updated pairing config for {event['title']} (ID {event_id}): {total_rounds} rounds, initial_color={initial_color}.",
            )
            return jsonify({"message": "Tournament configuration updated."}), 200
    except Exception as exc:
        print(f"Update Pairing Config Error: {exc}")
        return jsonify({"error": "Internal server error."}), 500
    finally:
        if conn:
            conn.close()


# --- ADMIN: SYNC PLAYERS FROM EVENT REGISTRATIONS ---
@pairings_bp.route("/api/admin/events/<int:event_id>/pairings/sync-players", methods=["POST"])
@jwt_required()
def sync_players_route(event_id):
    if not verify_admin_privileges():
        return jsonify({"error": "Admin access required."}), 403

    admin_email = get_jwt_identity()
    conn = None
    try:
        conn = get_db_connection()
        with conn.cursor() as cur:
            event = _fetch_event(cur, event_id)
            if not event:
                return jsonify({"error": "Event not found."}), 404
            _ensure_config(cur, event_id)
            added, updated, total_regs = _sync_players_from_registrations(cur, event_id, event["title"])
            conn.commit()
            log_admin_action(
                admin_email,
                "SYNC_PAIRING_PLAYERS",
                f"Synced registrations for {event['title']} (ID {event_id}): added={added}, updated={updated}, total_regs={total_regs}.",
            )
            return jsonify({
                "message": f"Synced {total_regs} registered players ({added} added, {updated} refreshed).",
                "added": added,
                "updated": updated,
                "total_registrations": total_regs,
            }), 200
    except Exception as exc:
        print(f"Sync Players Error: {exc}")
        return jsonify({"error": "Internal server error."}), 500
    finally:
        if conn:
            conn.close()


# --- ADMIN: ADD WALK-IN PLAYER ---
@pairings_bp.route("/api/admin/events/<int:event_id>/pairings/players", methods=["POST"])
@jwt_required()
def add_player(event_id):
    if not verify_admin_privileges():
        return jsonify({"error": "Admin access required."}), 403

    data = request.get_json(silent=True) or {}
    name = (data.get("name") or "").strip()
    roll_no = (data.get("roll_no") or "").strip()
    email = (data.get("email") or "").strip()
    chess_username = (data.get("chess_username") or "").strip()
    title = normalize_title(data.get("title"))
    fide_id = (data.get("fide_id") or "").strip()
    try:
        rating = max(0, int(data.get("rating") or 0))
    except (TypeError, ValueError):
        return jsonify({"error": "Rating must be a valid non-negative integer."}), 400

    if not name:
        return jsonify({"error": "Player name is required."}), 400

    admin_email = get_jwt_identity()
    conn = None
    try:
        conn = get_db_connection()
        with conn.cursor() as cur:
            event = _fetch_event(cur, event_id)
            if not event:
                return jsonify({"error": "Event not found."}), 404
            _ensure_config(cur, event_id)

            matched_user_id = None
            matched_contact = "Admin Added"
            if email or roll_no:
                if email:
                    cur.execute(
                        """
                        SELECT id, name, roll_no, email, COALESCE(contact, ''), COALESCE(chess_username, ''), ROUND(COALESCE(iitk_rating, 1000.0))::int
                        FROM users WHERE LOWER(email) = LOWER(%s) LIMIT 1
                        """,
                        (email,),
                    )
                else:
                    cur.execute(
                        """
                        SELECT id, name, roll_no, email, COALESCE(contact, ''), COALESCE(chess_username, ''), ROUND(COALESCE(iitk_rating, 1000.0))::int
                        FROM users WHERE LOWER(roll_no) = LOWER(%s) LIMIT 1
                        """,
                        (roll_no,),
                    )
                u_row = cur.fetchone()
                if u_row:
                    matched_user_id = u_row[0]
                    name = name or (u_row[1] or "").strip()
                    roll_no = roll_no or (u_row[2] or "").strip()
                    email = email or (u_row[3] or "").strip()
                    matched_contact = (u_row[4] or "").strip() or "Admin Added"
                    chess_username = chess_username or (u_row[5] or "").strip()
                    if "rating" not in data:
                        rating = int(u_row[6] or 1000)

            cur.execute("SELECT COALESCE(MAX(seed_no), 0) FROM tournament_players WHERE event_id = %s", (event_id,))
            next_seed = cur.fetchone()[0] + 1

            cur.execute(
                """
                INSERT INTO tournament_players
                    (event_id, user_id, name, roll_no, email, chess_username, rating, fide_id, title, seed_no)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                RETURNING id
                """,
                (event_id, matched_user_id, name, roll_no, email, chess_username, rating, fide_id, title, next_seed),
            )
            new_id = cur.fetchone()[0]

            if email or matched_user_id is not None:
                cur.execute(
                    """
                    INSERT INTO event_registrations (event_id, user_id, email, name, roll_no, contact, remarks)
                    SELECT %s, %s, %s, %s, %s, %s, 'Added by admin'
                    WHERE NOT EXISTS (
                        SELECT 1 FROM event_registrations
                        WHERE event_id = %s AND ((%s IS NOT NULL AND user_id = %s) OR (%s <> '' AND LOWER(email) = LOWER(%s)))
                    )
                    """,
                    (
                        event_id, matched_user_id, email, name, roll_no, matched_contact,
                        event_id, matched_user_id, matched_user_id, email, email,
                    ),
                )

            cur.execute("SELECT COUNT(*) FROM tournament_rounds WHERE event_id = %s", (event_id,))
            if cur.fetchone()[0] == 0:
                players = _fetch_players(cur, event_id)
                existing_seeds = {p["id"]: int(p.get("seed_no") or 0) for p in players}
                seed_updates = [
                    (sp.seed_no, sp.id)
                    for sp in seed_players(_to_player_records(players))
                    if existing_seeds.get(sp.id) != sp.seed_no
                ]
                if seed_updates:
                    cur.executemany("UPDATE tournament_players SET seed_no = %s WHERE id = %s", seed_updates)

            conn.commit()
            log_admin_action(admin_email, "ADD_PAIRING_PLAYER", f"Added player {name} to event ID {event_id}.")
            return jsonify({
                "message": "Player added.",
                "id": new_id,
                "player": {
                    "id": new_id,
                    "event_id": event_id,
                    "user_id": matched_user_id,
                    "name": name,
                    "roll_no": roll_no,
                    "chess_username": chess_username,
                    "rating": rating,
                    "fide_id": fide_id,
                    "title": title,
                    "seed_no": next_seed,
                    "is_active": True,
                    "points": 0.0,
                },
            }), 201
    except Exception as exc:
        if getattr(exc, "sqlstate", None) == "23505":
            return jsonify({"error": "A player with this email already exists in this tournament."}), 409
        print(f"Add Player Error: {exc}")
        return jsonify({"error": "Internal server error."}), 500
    finally:
        if conn:
            conn.close()


# --- ADMIN: UPDATE PLAYER ---
@pairings_bp.route("/api/admin/events/<int:event_id>/pairings/players/<int:player_id>", methods=["PUT", "DELETE"])
@jwt_required()
def modify_player(event_id, player_id):
    if not verify_admin_privileges():
        return jsonify({"error": "Admin access required."}), 403

    admin_email = get_jwt_identity()
    conn = None
    try:
        conn = get_db_connection()
        with conn.cursor() as cur:
            cur.execute(
                "SELECT id, name, user_id, COALESCE(email, '') FROM tournament_players WHERE id = %s AND event_id = %s",
                (player_id, event_id),
            )
            row = cur.fetchone()
            if not row:
                return jsonify({"error": "Player not found in this tournament."}), 404

            _, player_name, player_user_id, player_email = row

            if request.method == "DELETE":
                cur.execute(
                    """
                    SELECT 1 FROM tournament_pairings
                    WHERE event_id = %s AND (white_player_id = %s OR black_player_id = %s)
                    LIMIT 1
                    """,
                    (event_id, player_id, player_id),
                )
                if cur.fetchone():
                    return jsonify({
                        "error": "Cannot delete a player who already has pairings. Mark them as Withdrawn (Inactive) instead."
                    }), 400
                cur.execute("DELETE FROM tournament_players WHERE id = %s", (player_id,))
                if player_user_id is not None and player_email:
                    cur.execute(
                        "DELETE FROM event_registrations WHERE event_id = %s AND (user_id = %s OR LOWER(email) = LOWER(%s))",
                        (event_id, player_user_id, player_email),
                    )
                elif player_user_id is not None:
                    cur.execute(
                        "DELETE FROM event_registrations WHERE event_id = %s AND user_id = %s",
                        (event_id, player_user_id),
                    )
                elif player_email:
                    cur.execute(
                        "DELETE FROM event_registrations WHERE event_id = %s AND LOWER(email) = LOWER(%s)",
                        (event_id, player_email),
                    )
                conn.commit()
                log_admin_action(admin_email, "REMOVE_PAIRING_PLAYER", f"Removed player {player_name} (ID {player_id}) from event ID {event_id}.")
                return jsonify({"message": "Player removed."}), 200

            data = request.get_json(silent=True) or {}
            name = (data.get("name") or player_name).strip()
            roll_no = (data.get("roll_no") or "").strip()
            chess_username = (data.get("chess_username") or "").strip()
            title = normalize_title(data.get("title"))
            fide_id = (data.get("fide_id") or "").strip()
            is_active = bool(data.get("is_active", True))
            try:
                rating = max(0, int(data.get("rating") or 0))
            except (TypeError, ValueError):
                return jsonify({"error": "Rating must be a non-negative integer."}), 400

            cur.execute(
                """
                UPDATE tournament_players
                SET name = %s, roll_no = %s, chess_username = %s, rating = %s, fide_id = %s, title = %s, is_active = %s
                WHERE id = %s AND event_id = %s
                """,
                (name, roll_no, chess_username, rating, fide_id, title, is_active, player_id, event_id),
            )
            conn.commit()
            log_admin_action(admin_email, "UPDATE_PAIRING_PLAYER", f"Updated player {name} (ID {player_id}) in event ID {event_id}.")
            return jsonify({"message": "Player updated."}), 200
    except Exception as exc:
        print(f"Modify Player Error: {exc}")
        return jsonify({"error": "Internal server error."}), 500
    finally:
        if conn:
            conn.close()


# --- ADMIN: RE-SEED PLAYERS BY FIDE RATING ---
@pairings_bp.route("/api/admin/events/<int:event_id>/pairings/reseed", methods=["POST"])
@jwt_required()
def reseed_players_route(event_id):
    if not verify_admin_privileges():
        return jsonify({"error": "Admin access required."}), 403

    admin_email = get_jwt_identity()
    conn = None
    try:
        conn = get_db_connection()
        with conn.cursor() as cur:
            cur.execute("SELECT COUNT(*) FROM tournament_rounds WHERE event_id = %s", (event_id,))
            if cur.fetchone()[0] > 0:
                return jsonify({
                    "error": "Cannot re-seed after Round 1 has been paired. Delete rounds first if you wish to re-seed."
                }), 400

            players = _fetch_players(cur, event_id)
            if not players:
                return jsonify({"error": "No players to seed."}), 400

            seeded = seed_players(_to_player_records(players))
            for sp in seeded:
                cur.execute("UPDATE tournament_players SET seed_no = %s WHERE id = %s", (sp.seed_no, sp.id))

            conn.commit()
            log_admin_action(admin_email, "RESEED_TOURNAMENT", f"Re-seeded {len(seeded)} players for event ID {event_id}.")
            return jsonify({"message": f"Re-seeded {len(seeded)} players by FIDE rating, title, and name."}), 200
    except Exception as exc:
        print(f"Reseed Error: {exc}")
        return jsonify({"error": "Internal server error."}), 500
    finally:
        if conn:
            conn.close()


# --- ADMIN: GENERATE NEXT ROUND PAIRINGS (FIDE DUTCH) ---
@pairings_bp.route("/api/admin/events/<int:event_id>/pairings/rounds/generate", methods=["POST"])
@jwt_required()
def generate_round(event_id):
    if not verify_admin_privileges():
        return jsonify({"error": "Admin access required."}), 403

    data = request.get_json(silent=True) or {}
    half_byes = set(int(x) for x in (data.get("half_point_byes") or []))
    zero_byes = set(int(x) for x in (data.get("zero_point_byes") or []))
    admin_email = get_jwt_identity()

    conn = None
    try:
        conn = get_db_connection()
        with conn.cursor() as cur:
            event = _fetch_event(cur, event_id)
            if not event:
                return jsonify({"error": "Event not found."}), 404

            if not event.get("is_rated", True):
                return jsonify({"error": "Pairings are disabled for unrated external tournaments."}), 400

            cfg = _ensure_config(cur, event_id)

            # Auto-sync if no players exist yet in tournament_players
            players = _fetch_players(cur, event_id)
            if not players:
                _sync_players_from_registrations(cur, event_id, event["title"])
                players = _fetch_players(cur, event_id)

            if len([p for p in players if p["is_active"]]) < 2:
                return jsonify({"error": "At least 2 active players are required to generate pairings."}), 400

            rounds_meta, raw_pairings = _fetch_rounds_and_pairings(cur, event_id)
            existing_round_nums = sorted(rounds_meta.keys())
            next_round = (existing_round_nums[-1] + 1) if existing_round_nums else 1

            if next_round > cfg["total_rounds"]:
                return jsonify({
                    "error": f"All {cfg['total_rounds']} rounds have already been paired. Increase Total Rounds in config if needed."
                }), 400

            # Verify previous round has all results entered
            if existing_round_nums:
                prev_round = existing_round_nums[-1]
                pending = [p for p in raw_pairings if p["round_number"] == prev_round and p["result"] == "*"]
                if pending:
                    return jsonify({
                        "error": f"Round {prev_round} still has {len(pending)} pending game(s). Enter all results before pairing Round {next_round}."
                    }), 400

                # Mark previous round completed if not already
                cur.execute(
                    "UPDATE tournament_rounds SET status = 'completed', completed_at = COALESCE(completed_at, NOW()) WHERE event_id = %s AND round_number = %s",
                    (event_id, prev_round),
                )

            player_records = _to_player_records(players)
            # Ensure seed_no is set if any are 0
            if any(p.seed_no <= 0 for p in player_records):
                player_records = seed_players(player_records)
                for sp in player_records:
                    cur.execute("UPDATE tournament_players SET seed_no = %s WHERE id = %s", (sp.seed_no, sp.id))

            planned_boards = generate_fide_pairings(
                player_records,
                raw_pairings,
                round_number=next_round,
                initial_color=cfg["initial_color"],
                requested_half_byes=half_byes,
                requested_zero_byes=zero_byes,
            )

            cur.execute(
                "INSERT INTO tournament_rounds (event_id, round_number, status) VALUES (%s, %s, 'paired')",
                (event_id, next_round),
            )
            for pb in planned_boards:
                cur.execute(
                    """
                    INSERT INTO tournament_pairings
                        (event_id, round_number, board_number, white_player_id, black_player_id, result, is_bye)
                    VALUES (%s, %s, %s, %s, %s, %s, %s)
                    """,
                    (
                        event_id,
                        next_round,
                        pb.board_number,
                        pb.white_player_id,
                        pb.black_player_id,
                        pb.result,
                        pb.is_bye,
                    ),
                )

            cur.execute(
                "UPDATE tournament_configs SET current_round = %s, status = 'ongoing', updated_at = NOW() WHERE event_id = %s",
                (next_round, event_id),
            )
            conn.commit()
            log_admin_action(
                admin_email,
                "GENERATE_ROUND_PAIRINGS",
                f"Generated Round {next_round} pairings ({len(planned_boards)} boards) for {event['title']} (ID {event_id}).",
            )
            return jsonify({
                "message": f"Round {next_round} pairings generated successfully.",
                "round_number": next_round,
                "boards_count": len(planned_boards),
            }), 201

    except PairingError as exc:
        if conn:
            conn.rollback()
        return jsonify({"error": str(exc)}), 400
    except Exception as exc:
        print(f"Generate Round Error: {exc}")
        return jsonify({"error": "Failed to generate round pairings."}), 500
    finally:
        if conn:
            conn.close()


# --- ADMIN: UPDATE BOARD RESULT OR MANUAL SWAP ---
@pairings_bp.route("/api/admin/events/<int:event_id>/pairings/rounds/<int:round_number>/boards/<int:board_id>", methods=["PUT"])
@jwt_required()
def update_board(event_id, round_number, board_id):
    if not verify_admin_privileges():
        return jsonify({"error": "Admin access required."}), 403

    data = request.get_json(silent=True) or {}
    admin_email = get_jwt_identity()

    conn = None
    try:
        conn = get_db_connection()
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT id, white_player_id, black_player_id, result, is_bye, notes
                FROM tournament_pairings
                WHERE id = %s AND event_id = %s AND round_number = %s
                """,
                (board_id, event_id, round_number),
            )
            board = cur.fetchone()
            if not board:
                return jsonify({"error": "Board pairing not found."}), 404

            _, white_id, black_id, current_result, is_bye, current_notes = board
            new_result = (data.get("result") if "result" in data else current_result).strip()
            new_notes = (data.get("notes") if "notes" in data else current_notes) or ""
            swap_colors = bool(data.get("swap_colors", False))

            if is_bye:
                if new_result not in VALID_BYE_RESULTS:
                    return jsonify({"error": "Bye boards must have result BYE, HALF_BYE, or ZERO_BYE."}), 400
            else:
                if new_result not in VALID_BOARD_RESULTS:
                    return jsonify({"error": "Invalid game result."}), 400

            if swap_colors and not is_bye and black_id is not None:
                white_id, black_id = black_id, white_id

            cur.execute(
                """
                UPDATE tournament_pairings
                SET white_player_id = %s, black_player_id = %s, result = %s, notes = %s
                WHERE id = %s
                """,
                (white_id, black_id, new_result, new_notes[:255], board_id),
            )

            # Check if all boards in this round are resolved
            cur.execute(
                "SELECT COUNT(*) FROM tournament_pairings WHERE event_id = %s AND round_number = %s AND result = '*'",
                (event_id, round_number),
            )
            pending_count = cur.fetchone()[0]
            round_status = "completed" if pending_count == 0 else "paired"
            cur.execute(
                """
                UPDATE tournament_rounds
                SET status = %s, completed_at = CASE WHEN %s = 'completed' THEN COALESCE(completed_at, NOW()) ELSE NULL END
                WHERE event_id = %s AND round_number = %s
                """,
                (round_status, round_status, event_id, round_number),
            )

            # Update tournament status if final round completed
            cfg = _ensure_config(cur, event_id)
            if round_number >= cfg["total_rounds"] and round_status == "completed":
                cur.execute(
                    "UPDATE tournament_configs SET status = 'completed', updated_at = NOW() WHERE event_id = %s",
                    (event_id,),
                )
            elif cfg["status"] == "completed" and round_status == "paired":
                cur.execute(
                    "UPDATE tournament_configs SET status = 'ongoing', updated_at = NOW() WHERE event_id = %s",
                    (event_id,),
                )

            conn.commit()
            log_admin_action(
                admin_email,
                "UPDATE_PAIRING_RESULT",
                f"Updated Round {round_number} Board ID {board_id} (Event ID {event_id}): result={new_result}, swap={swap_colors}.",
            )
            return jsonify({"message": "Board updated.", "round_status": round_status}), 200
    except Exception as exc:
        print(f"Update Board Error: {exc}")
        return jsonify({"error": "Internal server error."}), 500
    finally:
        if conn:
            conn.close()


# --- ADMIN: DELETE LATEST ROUND ---
@pairings_bp.route("/api/admin/events/<int:event_id>/pairings/rounds/<int:round_number>", methods=["DELETE"])
@jwt_required()
def delete_round(event_id, round_number):
    if not verify_admin_privileges():
        return jsonify({"error": "Admin access required."}), 403

    admin_email = get_jwt_identity()
    conn = None
    try:
        conn = get_db_connection()
        with conn.cursor() as cur:
            cur.execute(
                "SELECT COALESCE(MAX(round_number), 0) FROM tournament_rounds WHERE event_id = %s",
                (event_id,),
            )
            latest_round = cur.fetchone()[0]
            if latest_round == 0:
                return jsonify({"error": "No rounds exist to delete."}), 404
            if round_number != latest_round:
                return jsonify({"error": f"Only the latest round (Round {latest_round}) can be deleted."}), 400

            cur.execute(
                "DELETE FROM tournament_pairings WHERE event_id = %s AND round_number = %s",
                (event_id, round_number),
            )
            cur.execute(
                "DELETE FROM tournament_rounds WHERE event_id = %s AND round_number = %s",
                (event_id, round_number),
            )

            new_current = round_number - 1
            new_status = "setup" if new_current == 0 else "ongoing"
            cur.execute(
                "UPDATE tournament_configs SET current_round = %s, status = %s, updated_at = NOW() WHERE event_id = %s",
                (new_current, new_status, event_id),
            )
            conn.commit()
            log_admin_action(
                admin_email,
                "DELETE_PAIRING_ROUND",
                f"Deleted Round {round_number} pairings for event ID {event_id}.",
            )
            return jsonify({"message": f"Round {round_number} deleted."}), 200
    except Exception as exc:
        print(f"Delete Round Error: {exc}")
        return jsonify({"error": "Internal server error."}), 500
    finally:
        if conn:
            conn.close()


# --- ADMIN: PUBLISH COMPUTED FIDE STANDINGS TO OFFICIAL EVENT STANDINGS ---
@pairings_bp.route("/api/admin/events/<int:event_id>/pairings/publish-standings", methods=["POST"])
@jwt_required()
def publish_standings(event_id):
    if not verify_admin_privileges():
        return jsonify({"error": "Admin access required."}), 403

    admin_email = get_jwt_identity()
    conn = None
    try:
        conn = get_db_connection()
        with conn.cursor() as cur:
            event = _fetch_event(cur, event_id)
            if not event:
                return jsonify({"error": "Event not found."}), 404

            players = _fetch_players(cur, event_id)
            _, raw_pairings = _fetch_rounds_and_pairings(cur, event_id)
            standings = compute_standings(_to_player_records(players), raw_pairings)

            formatted = [
                {
                    "rank": str(row["rank"]),
                    "name": row["name"],
                    "roll_no": row["roll_no"],
                    "score": str(row["points"]),
                    "tb1": str(row["bh_cut1"]),
                    "tb2": str(row["sb"]),
                }
                for row in standings
            ]
            standings_str = json.dumps(formatted)

            cur.execute("SELECT id FROM event_standings WHERE event_id = %s", (event_id,))
            existing = cur.fetchone()
            if existing:
                cur.execute(
                    "UPDATE event_standings SET standings_json = %s, updated_at = NOW() WHERE event_id = %s",
                    (standings_str, event_id),
                )
            else:
                cur.execute(
                    "INSERT INTO event_standings (event_id, standings_json) VALUES (%s, %s)",
                    (event_id, standings_str),
                )

            conn.commit()
            log_admin_action(
                admin_email,
                "PUBLISH_PAIRING_STANDINGS",
                f"Published FIDE standings ({len(formatted)} players) for {event['title']} (ID {event_id}).",
            )
            return jsonify({"message": "Standings published to Event Results successfully!"}), 200
    except Exception as exc:
        print(f"Publish Standings Error: {exc}")
        return jsonify({"error": "Internal server error."}), 500
    finally:
        if conn:
            conn.close()


# --- ADMIN: APPLY GLICKO-2 RATINGS FOR COMPLETED TOURNAMENT ---
@pairings_bp.route("/api/admin/events/<int:event_id>/pairings/apply-ratings", methods=["POST"])
@jwt_required()
def apply_tournament_ratings(event_id):
    if not verify_admin_privileges():
        return jsonify({"error": "Admin access required."}), 403

    admin_email = get_jwt_identity()
    conn = None
    try:
        conn = get_db_connection()
        with conn.cursor() as cur:
            event = _fetch_event(cur, event_id)
            if not event:
                return jsonify({"error": "Event not found."}), 404

            if not event.get("is_rated", True):
                return jsonify({"error": "This tournament is marked as unrated and does not affect IITK ratings."}), 400

            cfg = _ensure_config(cur, event_id)
            if cfg.get("ratings_applied"):
                return jsonify({"error": "Glicko-2 ratings have already been applied for this tournament."}), 409

            _, raw_pairings = _fetch_rounds_and_pairings(cur, event_id)
            if not raw_pairings:
                return jsonify({"error": "No rounds have been paired for this tournament yet."}), 400

            pending = [p for p in raw_pairings if p["result"] == "*"]
            if pending:
                return jsonify({"error": f"Finish all {len(pending)} pending game(s) before applying ratings."}), 400

            players = _fetch_players(cur, event_id)
            played_games = [
                (p["white_player_id"], p["black_player_id"], p["result"])
                for p in raw_pairings
                if not p.get("is_bye") and p.get("black_player_id") is not None and p["result"] in ("1-0", "0-1", "1/2-1/2")
            ]
            if not played_games:
                return jsonify({"error": "No played games found to rate."}), 400

            rated_members = apply_glicko2_ratings_for_event(
                cur,
                event_id,
                players=players,
                raw_pairings=raw_pairings,
            )

            cur.execute(
                "UPDATE tournament_configs SET ratings_applied = TRUE, ratings_applied_at = NOW(), updated_at = NOW() WHERE event_id = %s",
                (event_id,),
            )
            conn.commit()
            log_admin_action(
                admin_email,
                "APPLY_GLICKO2_RATINGS",
                f"Applied IITK Glicko-2 ratings for {event['title']} (ID {event_id}): {rated_members} member(s) updated.",
            )
            return jsonify({
                "message": f"Glicko-2 ratings updated for {rated_members} club member(s)!",
                "rated_members": rated_members,
            }), 200
    except Exception as exc:
        if conn:
            conn.rollback()
        print(f"Apply Ratings Error: {exc}")
        return jsonify({"error": "Internal server error."}), 500
    finally:
        if conn:
            conn.close()


# --- PUBLIC: CLUB GLICKO-2 RATINGS LEADERBOARD ---
@pairings_bp.route("/api/ratings", methods=["GET"])
def get_club_ratings():
    conn = None
    try:
        conn = get_db_connection()
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT id, name, roll_no, chess_username,
                       COALESCE(iitk_rating, 1000.0) AS iitk_rating,
                       COALESCE(iitk_rd, 350.0) AS iitk_rd,
                       COALESCE(iitk_games_played, 0) AS iitk_games_played
                FROM users
                ORDER BY COALESCE(iitk_rating, 1000.0) DESC, COALESCE(iitk_games_played, 0) DESC, name ASC
                """
            )
            cols = [col[0] for col in cur.description]
            rows = [dict(zip(cols, r)) for r in cur.fetchall()]
            return jsonify(rows), 200
    except Exception as exc:
        print(f"Get Club Ratings Error: {exc}")
        return jsonify({"error": "Failed to load club ratings."}), 500
    finally:
        if conn:
            conn.close()
