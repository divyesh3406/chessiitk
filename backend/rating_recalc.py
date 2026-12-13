from typing import Iterable, List, Optional, Sequence

from glicko2 import (
    DEFAULT_RD,
    DEFAULT_RATING,
    DEFAULT_VOLATILITY,
    GlickoPlayer,
    rate_tournament_glicko2,
)


def apply_glicko2_ratings_for_event(
    cur,
    event_id: int,
    players: Optional[Sequence[dict]] = None,
    raw_pairings: Optional[Sequence[dict]] = None,
) -> int:
    """Apply Glicko-2 updates for a completed tournament and record rating history."""
    if players is None:
        cur.execute(
            """
            SELECT id, user_id
            FROM tournament_players
            WHERE event_id = %s
            ORDER BY id ASC
            """,
            (event_id,),
        )
        players = [{"id": r[0], "user_id": r[1]} for r in cur.fetchall()]

    if raw_pairings is None:
        cur.execute(
            """
            SELECT white_player_id, black_player_id, result, is_bye
            FROM tournament_pairings
            WHERE event_id = %s
            ORDER BY round_number ASC, board_number ASC
            """,
            (event_id,),
        )
        raw_pairings = [
            {"white_player_id": r[0], "black_player_id": r[1], "result": r[2], "is_bye": r[3]}
            for r in cur.fetchall()
        ]

    played_games = [
        (p["white_player_id"], p["black_player_id"], p["result"])
        for p in raw_pairings
        if not p.get("is_bye")
        and p.get("black_player_id") is not None
        and p.get("result") in ("1-0", "0-1", "1/2-1/2")
    ]
    if not played_games or not players:
        return 0

    user_ids = [p["user_id"] for p in players if p.get("user_id") is not None]
    users_glicko = {}
    if user_ids:
        cur.execute(
            """
            SELECT id, COALESCE(iitk_rating, %s), COALESCE(iitk_rd, %s), COALESCE(iitk_volatility, %s)
            FROM users WHERE id = ANY(%s)
            """,
            (DEFAULT_RATING, DEFAULT_RD, DEFAULT_VOLATILITY, user_ids),
        )
        for uid, rtg, rd, vol in cur.fetchall():
            users_glicko[uid] = (float(rtg), float(rd), float(vol))

    glicko_players = {}
    tp_to_user = {}
    for p in players:
        uid = p.get("user_id")
        tp_to_user[p["id"]] = uid
        if uid in users_glicko:
            rtg, rd, vol = users_glicko[uid]
        else:
            rtg, rd, vol = DEFAULT_RATING, DEFAULT_RD, DEFAULT_VOLATILITY
        glicko_players[p["id"]] = GlickoPlayer(player_id=p["id"], rating=rtg, rd=rd, volatility=vol)

    updates = rate_tournament_glicko2(glicko_players, played_games)
    rated_members = 0
    for tp_id, upd in updates.items():
        uid = tp_to_user.get(tp_id)
        if uid is None or uid not in users_glicko:
            continue

        cur.execute(
            """
            UPDATE users
            SET iitk_rating = %s,
                iitk_rd = %s,
                iitk_volatility = %s,
                iitk_games_played = COALESCE(iitk_games_played, 0) + %s
            WHERE id = %s
            """,
            (upd.rating_after, upd.rd_after, upd.volatility_after, upd.games_played, uid),
        )
        cur.execute(
            """
            INSERT INTO tournament_rating_history
                (event_id, user_id, rating_before, rd_before, rating_after, rd_after, volatility_after, games_played, score)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
            ON CONFLICT (event_id, user_id) DO NOTHING
            """,
            (
                event_id,
                uid,
                upd.rating_before,
                upd.rd_before,
                upd.rating_after,
                upd.rd_after,
                upd.volatility_after,
                upd.games_played,
                upd.score,
            ),
        )
        rated_members += 1

    return rated_members


def recalculate_all_club_ratings(cur, extra_user_ids: Optional[Iterable[int]] = None) -> dict:
    """
    Reset all affected club members to baseline (1000, RD 350, vol 0.06, 0 games)
    and chronologically replay all remaining rated tournaments.
    """
    affected_ids = set(int(uid) for uid in (extra_user_ids or []) if uid is not None)

    cur.execute("SELECT DISTINCT user_id FROM tournament_rating_history")
    for row in cur.fetchall():
        if row and row[0] is not None:
            affected_ids.add(int(row[0]))

    # Any unrated event should not stay marked as ratings_applied
    cur.execute(
        """
        UPDATE tournament_configs tc
        SET ratings_applied = FALSE, ratings_applied_at = NULL, updated_at = NOW()
        FROM events e
        WHERE tc.event_id = e.id
          AND COALESCE(e.is_rated, TRUE) = FALSE
          AND COALESCE(tc.ratings_applied, FALSE) = TRUE
        """
    )

    if not affected_ids:
        return {"reset_users": 0, "replayed_events": 0}

    affected_list: List[int] = sorted(affected_ids)
    cur.execute("DELETE FROM tournament_rating_history")
    cur.execute(
        """
        UPDATE users
        SET iitk_rating = %s,
            iitk_rd = %s,
            iitk_volatility = %s,
            iitk_games_played = 0
        WHERE id = ANY(%s)
        """,
        (DEFAULT_RATING, DEFAULT_RD, DEFAULT_VOLATILITY, affected_list),
    )

    cur.execute(
        """
        SELECT e.id
        FROM events e
        JOIN tournament_configs tc ON tc.event_id = e.id
        WHERE COALESCE(e.is_rated, TRUE) = TRUE
          AND COALESCE(tc.ratings_applied, FALSE) = TRUE
        ORDER BY COALESCE(e.event_end_date, e.event_date) ASC,
                 COALESCE(tc.ratings_applied_at, e.created_at) ASC,
                 e.id ASC
        """
    )
    remaining_event_ids = [int(r[0]) for r in cur.fetchall()]

    replayed_events = 0
    for ev_id in remaining_event_ids:
        apply_glicko2_ratings_for_event(cur, ev_id)
        replayed_events += 1

    return {"reset_users": len(affected_list), "replayed_events": replayed_events}
