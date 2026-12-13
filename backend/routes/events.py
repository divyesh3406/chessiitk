from datetime import date, datetime, timezone
from flask import Blueprint, request, jsonify
from flask_jwt_extended import get_jwt, get_jwt_identity, jwt_required
from config.db import get_db_connection
from rating_recalc import recalculate_all_club_ratings
from routes.pairings import sync_single_registrant_to_pairings
from urllib.parse import urlparse

events_bp = Blueprint('events', __name__)


def parse_registration_deadline(value):
    if value is None or (isinstance(value, str) and not value.strip()):
        return None, None
    if not isinstance(value, str):
        return None, "Invalid registration deadline format."
    try:
        raw = value.strip()
        if raw.endswith('Z'):
            raw = raw[:-1] + '+00:00'
        parsed = datetime.fromisoformat(raw)
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return parsed, None
    except ValueError:
        return None, "Registration deadline must be a valid ISO timestamp."


def parse_is_rated(value, default=True):
    if value is None:
        return default
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        lowered = value.strip().lower()
        if lowered in ('false', '0', 'no', 'off', 'unrated'):
            return False
        if lowered in ('true', '1', 'yes', 'on', 'rated'):
            return True
    return bool(value)


def is_deadline_passed(deadline_val):
    if deadline_val is None:
        return False
    if deadline_val.tzinfo is None:
        deadline_val = deadline_val.replace(tzinfo=timezone.utc)
    return deadline_val <= datetime.now(timezone.utc)


def secretary_required():
    jwt_data = get_jwt() or {}
    role = jwt_data.get('role')
    if role not in ('secretary', 'admin'):
        return jsonify({"error": "Secretary privileges required."}), 403
    return None


def is_safe_registration_link(value):
    if not value:
        return True
    if not isinstance(value, str):
        return False
    parsed = urlparse(value.strip())
    return parsed.scheme in {'http', 'https'} and bool(parsed.netloc)


@events_bp.route('/api/events', methods=['POST'])
@jwt_required()
def create_event():
    authorization_error = secretary_required()
    if authorization_error:
        return authorization_error

    data = request.get_json(silent=True) or {}
    
    title = (data.get('title') or '').strip()
    event_type = (data.get('event_type') or '').strip()
    short_description = data.get('short_description')
    event_briefing = data.get('event_briefing')
    event_date = data.get('event_date') 
    event_time = data.get('event_time')
    location = data.get('location')
    format_type = data.get('format')
    register_link = data.get('register_link')
    event_end_date = data.get('event_end_date') or None
    is_rated = parse_is_rated(data.get('is_rated'), default=True)
    registration_deadline, deadline_error = parse_registration_deadline(data.get('registration_deadline'))

    # Basic validation
    if not title or not event_type or not event_date or not event_time:
        return jsonify({"error": "Missing required fields (title, event_type, event_date, event_time)."}), 400
    if not is_safe_registration_link(register_link):
        return jsonify({"error": "Registration link must be a valid HTTP(S) URL."}), 400
    if deadline_error:
        return jsonify({"error": deadline_error}), 400

    conn = None
    try:
        conn = get_db_connection()
        cur = conn.cursor()
        
        query = """
            INSERT INTO events (
                title, event_type, short_description, event_briefing, 
                event_date, event_time, location, format, register_link, event_end_date, is_rated, registration_deadline
            ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
        """
        cur.execute(query, (
            title, event_type, short_description, event_briefing, 
            event_date, event_time, location, format_type, register_link, event_end_date, is_rated, registration_deadline
        ))
        
        conn.commit()
        cur.close()
        return jsonify({"message": "Event created successfully!"}), 201

    except Exception as e:
        print(f"Error inserting event: {e}")
        return jsonify({"error": "Database insertion failed"}), 500
    finally:
        if conn:
            conn.close()
    
@events_bp.route('/api/events', methods=['GET'])
def get_events():
    conn = None
    try:
        conn = get_db_connection()
        cur = conn.cursor() 
        
        cur.execute("""
            SELECT e.*, EXISTS (
                SELECT 1 FROM event_standings es 
                WHERE es.event_id = e.id 
                  AND es.standings_json IS NOT NULL 
                  AND es.standings_json::text <> '[]'
                  AND es.standings_json::text <> '""'
                  AND es.standings_json::text <> 'null'
            ) as has_standings,
            EXISTS (
                SELECT 1 FROM tournament_rounds tr
                WHERE tr.event_id = e.id
            ) as has_pairings
            FROM events e ORDER BY e.event_date ASC
        """)
        
        columns = [col[0] for col in cur.description]
        events_data = [dict(zip(columns, row)) for row in cur.fetchall()]
        
        cur.close()
        return jsonify(events_data), 200

    except Exception as e:
        print(f"Error fetching events: {e}")
        return jsonify({"error": "Failed to fetch events"}), 500
    finally:
        if conn:
            conn.close()


@events_bp.route('/api/events/my-registrations', methods=['GET'])
@jwt_required()
def get_my_registrations():
    email = (get_jwt_identity() or '').strip()
    conn = None
    try:
        conn = get_db_connection()
        with conn.cursor() as cur:
            # Query user ID from users
            cur.execute("SELECT id FROM users WHERE LOWER(email) = LOWER(%s)", (email,))
            user = cur.fetchone()
            if not user:
                return jsonify([]), 200

            # Fetch all event IDs the user registered for
            cur.execute("SELECT event_id FROM event_registrations WHERE user_id = %s", (user[0],))
            rows = cur.fetchall()
            registered_ids = [row[0] for row in rows]
            return jsonify(registered_ids), 200
    except Exception as e:
        print(f"Error fetching user registrations: {e}")
        return jsonify({"error": "Internal server error"}), 500
    finally:
        if conn:
            conn.close()


@events_bp.route('/api/events/<int:event_id>/registrations', methods=['POST'])
@jwt_required()
def register_for_event(event_id):
    data = request.get_json(silent=True) or {}
    remarks = (data.get('remarks') or '').strip()
    if len(remarks) > 2000:
        return jsonify({"error": "Remarks must be at most 2000 characters."}), 400

    email = (get_jwt_identity() or '').strip()
    conn = None
    try:
        conn = get_db_connection()
        with conn.cursor() as cur:
            cur.execute(
                "SELECT id, event_date, event_end_date, title, registration_deadline FROM events WHERE id = %s FOR UPDATE",
                (event_id,),
            )
            event = cur.fetchone()
            if not event:
                return jsonify({"error": "Event not found."}), 404

            event_title = (event[3] or '').lower()
            if event_id == 8 or 'fresher' in event_title:
                return jsonify({"error": "Registration is closed for the Fresher's Chess League."}), 400

            if 'candidate' in event_title:
                return jsonify({"error": "Registration is not available for the Candidates event."}), 400

            closing_date = event[2] or event[1]
            if closing_date and closing_date < date.today():
                return jsonify({"error": "Registration is closed because this event has ended."}), 400

            if is_deadline_passed(event[4]):
                return jsonify({"error": "Registration deadline has passed."}), 400

            cur.execute(
                """
                SELECT id, email, name, roll_no, contact, COALESCE(chess_username, '')
                FROM users WHERE LOWER(email) = LOWER(%s)
                """,
                (email,),
            )
            user = cur.fetchone()
            if not user or not all(user[1:5]):
                return jsonify({"error": "Complete your profile before registering."}), 400

            try:
                # 1. Insert into general event_registrations table
                cur.execute(
                    """
                    INSERT INTO event_registrations
                        (event_id, user_id, email, name, roll_no, contact, remarks)
                    VALUES (%s, %s, %s, %s, %s, %s, %s)
                    """,
                    (event_id, user[0], user[1], user[2], user[3], user[4], remarks),
                )

                # Sync registrant directly into tournament_players for pairings
                sync_single_registrant_to_pairings(
                    cur, event_id, user[0], user[2], user[3], user[1], user[5]
                )
                
                # 2. If this is the Fresher's Chess League (event ID 8), also sync to legacy "fclEntries" table
                if event_id == 8:
                    cur.execute("SELECT chess_username, secondary_email FROM users WHERE id = %s", (user[0],))
                    extra = cur.fetchone()
                    chess_username = extra[0] if extra else ""
                    secondary_email = extra[1] if extra else ""
                    
                    cur.execute("SELECT 1 FROM \"fclEntries\" WHERE LOWER(email) = LOWER(%s)", (user[1],))
                    if not cur.fetchone():
                        cur.execute(
                            """
                            INSERT INTO "fclEntries"
                                (email, name, roll_no, chess_username, contact, secondary_email)
                            VALUES (%s, %s, %s, %s, %s, %s)
                            """,
                            (user[1], user[2], user[3], chess_username, user[4], secondary_email)
                        )
            except Exception as error:
                if getattr(error, 'sqlstate', None) == '23505':
                    return jsonify({"error": "You are already registered for this event."}), 409
                raise

            conn.commit()
            return jsonify({"message": "Event registration confirmed."}), 201
    except Exception as error:
        print(f"Event registration error: {error}")
        return jsonify({"error": "Could not register for this event."}), 500
    finally:
        if conn:
            conn.close()
    
@events_bp.route('/api/events/<int:event_id>', methods=['PUT', 'DELETE', 'OPTIONS'])
@jwt_required(optional=True)
def modify_event(event_id):
    if request.method == 'OPTIONS':
        return jsonify({"message": "CORS preflight successful"}), 200

    authorization_error = secretary_required()
    if authorization_error:
        return authorization_error

    conn = None
    try:
        conn = get_db_connection()
        cur = conn.cursor()

        if request.method == 'DELETE':
            cur.execute(
                "SELECT DISTINCT user_id FROM tournament_rating_history WHERE event_id = %s",
                (event_id,),
            )
            deleted_rated_users = [row[0] for row in cur.fetchall() if row and row[0] is not None]

            cur.execute("DELETE FROM events WHERE id = %s", (event_id,))
            if cur.rowcount == 0:
                cur.close()
                return jsonify({"error": "Event not found."}), 404

            recalc_summary = {"reset_users": 0, "replayed_events": 0}
            if deleted_rated_users:
                recalc_summary = recalculate_all_club_ratings(cur, deleted_rated_users)

            conn.commit()
            cur.close()
            return jsonify({
                "message": "Event deleted successfully!",
                "recalculated_ratings": bool(deleted_rated_users),
                "recalculation": recalc_summary,
            }), 200

        if request.method == 'PUT':
            data = request.get_json(silent=True) or {}
            if not is_safe_registration_link(data.get('register_link')):
                return jsonify({"error": "Registration link must be a valid HTTP(S) URL."}), 400
            registration_deadline, deadline_error = parse_registration_deadline(data.get('registration_deadline'))
            if deadline_error:
                return jsonify({"error": deadline_error}), 400
            is_rated = parse_is_rated(data.get('is_rated'), default=True)
            
            query = """
                UPDATE events 
                SET title=%s, event_type=%s, short_description=%s, event_briefing=%s, 
                    event_date=%s, event_time=%s, location=%s, format=%s, register_link=%s,
                    event_end_date=%s, is_rated=%s, registration_deadline=%s
                WHERE id = %s
            """
            cur.execute(query, (
                data.get('title'), data.get('event_type'), data.get('short_description'), 
                data.get('event_briefing'), data.get('event_date'), data.get('event_time'), 
                data.get('location'), data.get('format'), data.get('register_link'),
                data.get('event_end_date') or None,
                is_rated,
                registration_deadline,
                event_id
            ))
            if cur.rowcount == 0:
                cur.close()
                return jsonify({"error": "Event not found."}), 404

            if not is_rated:
                cur.execute(
                    "SELECT DISTINCT user_id FROM tournament_rating_history WHERE event_id = %s",
                    (event_id,),
                )
                affected_uids = [row[0] for row in cur.fetchall() if row and row[0] is not None]
                if affected_uids:
                    cur.execute("DELETE FROM tournament_rating_history WHERE event_id = %s", (event_id,))
                    cur.execute(
                        """
                        UPDATE tournament_configs
                        SET ratings_applied = FALSE, ratings_applied_at = NULL, updated_at = NOW()
                        WHERE event_id = %s
                        """,
                        (event_id,),
                    )
                    recalculate_all_club_ratings(cur, affected_uids)

            conn.commit()
            cur.close()
            return jsonify({"message": "Event updated successfully!"}), 200

    except Exception as e:
        print(f"Error modifying event: {e}")
        return jsonify({"error": "Database operation failed"}), 500
    
    finally:
        if conn:
            conn.close()

@events_bp.route('/api/events/<int:event_id>/deadline', methods=['PUT', 'PATCH', 'OPTIONS'])
@jwt_required(optional=True)
def update_event_deadline(event_id):
    if request.method == 'OPTIONS':
        return jsonify({"message": "CORS preflight successful"}), 200

    authorization_error = secretary_required()
    if authorization_error:
        return authorization_error

    data = request.get_json(silent=True) or {}
    registration_deadline, deadline_error = parse_registration_deadline(data.get('registration_deadline'))
    if deadline_error:
        return jsonify({"error": deadline_error}), 400

    conn = None
    try:
        conn = get_db_connection()
        with conn.cursor() as cur:
            cur.execute(
                "UPDATE events SET registration_deadline = %s WHERE id = %s",
                (registration_deadline, event_id),
            )
            if cur.rowcount == 0:
                return jsonify({"error": "Event not found."}), 404
            conn.commit()
            return jsonify({
                "message": "Registration deadline updated successfully!",
                "registration_deadline": registration_deadline.isoformat() if registration_deadline else None,
            }), 200
    except Exception as e:
        print(f"Error updating registration deadline: {e}")
        return jsonify({"error": "Database operation failed"}), 500
    finally:
        if conn:
            conn.close()


@events_bp.route('/api/events/debug_log', methods=['POST'])
@jwt_required()
def debug_log():
    authorization_error = secretary_required()
    if authorization_error:
        return authorization_error

    data = request.get_json(silent=True) or {}
    raw_msg = str(data.get('msg', ''))[:500]
    # Strip dangerous control characters to prevent log injection
    sanitized_msg = "".join(ch for ch in raw_msg if ch.isprintable() or ch in ('\t', ' '))
    return jsonify({"status": "ok"}), 200
