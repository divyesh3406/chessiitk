"""
Creates/reuses the 'temp' tournament event, adds 10 fake users starting at 1000?,
simulates 5 FIDE Dutch Swiss rounds, and applies Glicko-2 ratings to verify
the end-to-end tournament + rating pipeline.
"""

import os
import sys
from pathlib import Path

import bcrypt
from dotenv import load_dotenv

BACKEND_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND_DIR))

load_dotenv(BACKEND_DIR / ".env")

from config.db import get_db_connection
from fide_pairing import PlayerRecord, compute_standings, generate_fide_pairings, seed_players
from glicko2 import DEFAULT_RD, DEFAULT_RATING, DEFAULT_VOLATILITY, GlickoPlayer, format_iitk_rating, rate_tournament_glicko2


FAKE_USERS = [
    {"name": "Sim Alpha", "roll_no": "230901", "email": "temp_sim_01@iitk.ac.in", "secondary": "temp_sim_01@example.com", "chess": "temp_sim_01", "contact": "9111110001", "strength": 10},
    {"name": "Sim Beta", "roll_no": "230902", "email": "temp_sim_02@iitk.ac.in", "secondary": "temp_sim_02@example.com", "chess": "temp_sim_02", "contact": "9111110002", "strength": 9},
    {"name": "Sim Gamma", "roll_no": "230903", "email": "temp_sim_03@iitk.ac.in", "secondary": "temp_sim_03@example.com", "chess": "temp_sim_03", "contact": "9111110003", "strength": 8},
    {"name": "Sim Delta", "roll_no": "230904", "email": "temp_sim_04@iitk.ac.in", "secondary": "temp_sim_04@example.com", "chess": "temp_sim_04", "contact": "9111110004", "strength": 7},
    {"name": "Sim Epsilon", "roll_no": "230905", "email": "temp_sim_05@iitk.ac.in", "secondary": "temp_sim_05@example.com", "chess": "temp_sim_05", "contact": "9111110005", "strength": 6},
    {"name": "Sim Zeta", "roll_no": "230906", "email": "temp_sim_06@iitk.ac.in", "secondary": "temp_sim_06@example.com", "chess": "temp_sim_06", "contact": "9111110006", "strength": 5},
    {"name": "Sim Eta", "roll_no": "230907", "email": "temp_sim_07@iitk.ac.in", "secondary": "temp_sim_07@example.com", "chess": "temp_sim_07", "contact": "9111110007", "strength": 4},
    {"name": "Sim Theta", "roll_no": "230908", "email": "temp_sim_08@iitk.ac.in", "secondary": "temp_sim_08@example.com", "chess": "temp_sim_08", "contact": "9111110008", "strength": 3},
    {"name": "Sim Iota", "roll_no": "230909", "email": "temp_sim_09@iitk.ac.in", "secondary": "temp_sim_09@example.com", "chess": "temp_sim_09", "contact": "9111110009", "strength": 2},
    {"name": "Sim Kappa", "roll_no": "230910", "email": "temp_sim_10@iitk.ac.in", "secondary": "temp_sim_10@example.com", "chess": "temp_sim_10", "contact": "9111110010", "strength": 1},
]


def main():
    dummy_pw_hash = bcrypt.hashpw(b"TempSimPlayer!2026", bcrypt.gensalt()).decode("utf-8")
    conn = get_db_connection()

    try:
        with conn.cursor() as cur:
            # 1. Ensure 'temp' event exists
            cur.execute("SELECT id FROM events WHERE LOWER(title) = 'temp' ORDER BY id DESC LIMIT 1")
            ev_row = cur.fetchone()
            if ev_row:
                event_id = ev_row[0]
                print(f"Using existing 'temp' event id={event_id}")
            else:
                cur.execute(
                    """
                    INSERT INTO events (title, event_type, event_date, event_end_date, event_time)
                    VALUES ('temp', 'Tournament', '2026-12-20', '2026-12-21', 'TBA')
                    RETURNING id
                    """
                )
                event_id = cur.fetchone()[0]
                print(f"Created 'temp' event id={event_id}")

            # Reset any previous rounds/history on 'temp' so this simulation is clean and repeatable
            cur.execute("DELETE FROM tournament_rating_history WHERE event_id = %s", (event_id,))
            cur.execute("DELETE FROM tournament_pairings WHERE event_id = %s", (event_id,))
            cur.execute("DELETE FROM tournament_rounds WHERE event_id = %s", (event_id,))
            cur.execute("DELETE FROM tournament_players WHERE event_id = %s", (event_id,))

            # 2. Ensure the 10 fake users exist at fresh 1000? rating
            strength_by_uid = {}
            for u in FAKE_USERS:
                cur.execute("SELECT id FROM users WHERE LOWER(email) = LOWER(%s)", (u["email"],))
                row = cur.fetchone()
                if row:
                    uid = row[0]
                    cur.execute(
                        """
                        UPDATE users
                        SET iitk_rating = %s, iitk_rd = %s, iitk_volatility = %s, iitk_games_played = 0
                        WHERE id = %s
                        """,
                        (DEFAULT_RATING, DEFAULT_RD, DEFAULT_VOLATILITY, uid),
                    )
                else:
                    cur.execute(
                        """
                        INSERT INTO users (
                            email, chess_username, password_hash, is_admin,
                            name, roll_no, contact, secondary_email, gender,
                            iitk_rating, iitk_rd, iitk_volatility, iitk_games_played
                        )
                        VALUES (%s, %s, %s, FALSE, %s, %s, %s, %s, 'Other', %s, %s, %s, 0)
                        RETURNING id
                        """,
                        (
                            u["email"], u["chess"], dummy_pw_hash,
                            u["name"], u["roll_no"], u["contact"], u["secondary"],
                            DEFAULT_RATING, DEFAULT_RD, DEFAULT_VOLATILITY,
                        ),
                    )
                    uid = cur.fetchone()[0]
                strength_by_uid[uid] = u["strength"]

                cur.execute(
                    """
                    INSERT INTO event_registrations (event_id, user_id, email, name, roll_no, contact, remarks)
                    VALUES (%s, %s, %s, %s, %s, %s, 'Simulated temp player')
                    ON CONFLICT (event_id, user_id) DO NOTHING
                    """,
                    (event_id, uid, u["email"], u["name"], u["roll_no"], u["contact"]),
                )

            # 3. Sync ALL registrants for 'temp' into tournament_players (including any real registration already on temp!)
            cur.execute(
                """
                SELECT er.user_id, er.name, er.roll_no, er.email, COALESCE(u.chess_username, ''),
                       ROUND(COALESCE(u.iitk_rating, 1000.0))::int
                FROM event_registrations er
                LEFT JOIN users u ON u.id = er.user_id
                WHERE er.event_id = %s
                ORDER BY er.created_at ASC, er.id ASC
                """,
                (event_id,),
            )
            registrants = cur.fetchall()
            tp_to_uid = {}
            tp_records = []
            for uid, name, roll_no, email, chess_u, rtg in registrants:
                cur.execute(
                    """
                    INSERT INTO tournament_players (event_id, user_id, name, roll_no, email, chess_username, rating)
                    VALUES (%s, %s, %s, %s, %s, %s, %s)
                    RETURNING id
                    """,
                    (event_id, uid, name, roll_no, email, chess_u, rtg),
                )
                tp_id = cur.fetchone()[0]
                tp_to_uid[tp_id] = uid
                if uid not in strength_by_uid:
                    strength_by_uid[uid] = 5  # mid-strength default for any real registrant
                tp_records.append(PlayerRecord(id=tp_id, name=name, roll_no=roll_no, chess_username=chess_u, rating=rtg))

            seeded = seed_players(tp_records)
            for sp in seeded:
                cur.execute("UPDATE tournament_players SET seed_no = %s WHERE id = %s", (sp.seed_no, sp.id))

            cur.execute(
                """
                INSERT INTO tournament_configs (event_id, system_type, total_rounds, current_round, initial_color, status, ratings_applied)
                VALUES (%s, 'fide_dutch', 5, 0, 'W', 'setup', FALSE)
                ON CONFLICT (event_id) DO UPDATE
                SET total_rounds = 5, current_round = 0, status = 'setup', ratings_applied = FALSE, ratings_applied_at = NULL
                """,
                (event_id,),
            )

            # 4. Simulate 5 FIDE Dutch Swiss rounds
            history = []
            for round_num in range(1, 6):
                boards = generate_fide_pairings(seeded, history, round_number=round_num, initial_color="W")
                cur.execute(
                    "INSERT INTO tournament_rounds (event_id, round_number, status, completed_at) VALUES (%s, %s, 'completed', NOW())",
                    (event_id, round_num),
                )
                for idx, pb in enumerate(boards):
                    if pb.is_bye:
                        res = pb.result
                    else:
                        w_str = strength_by_uid[tp_to_uid[pb.white_player_id]]
                        b_str = strength_by_uid[tp_to_uid[pb.black_player_id]]
                        diff = w_str - b_str
                        if abs(diff) <= 1 and (round_num + idx) % 3 == 0:
                            res = "1/2-1/2"
                        elif diff > 0:
                            res = "1-0"
                        elif diff < 0:
                            res = "0-1"
                        else:
                            res = "1-0" if (round_num + idx) % 2 == 0 else "0-1"

                    cur.execute(
                        """
                        INSERT INTO tournament_pairings
                            (event_id, round_number, board_number, white_player_id, black_player_id, result, is_bye)
                        VALUES (%s, %s, %s, %s, %s, %s, %s)
                        """,
                        (event_id, round_num, pb.board_number, pb.white_player_id, pb.black_player_id, res, pb.is_bye),
                    )
                    history.append({
                        "round_number": round_num,
                        "board_number": pb.board_number,
                        "white_player_id": pb.white_player_id,
                        "black_player_id": pb.black_player_id,
                        "result": res,
                        "is_bye": pb.is_bye,
                    })

            cur.execute(
                "UPDATE tournament_configs SET current_round = 5, status = 'completed', updated_at = NOW() WHERE event_id = %s",
                (event_id,),
            )

            # 5. Apply Glicko-2 ratings across the 5 rounds
            glicko_players = {}
            for tp_id, uid in tp_to_uid.items():
                cur.execute(
                    "SELECT COALESCE(iitk_rating, 1000.0), COALESCE(iitk_rd, 350.0), COALESCE(iitk_volatility, 0.06) FROM users WHERE id = %s",
                    (uid,),
                )
                rtg, rd, vol = cur.fetchone()
                glicko_players[tp_id] = GlickoPlayer(player_id=tp_id, rating=float(rtg), rd=float(rd), volatility=float(vol))

            played_games = [
                (p["white_player_id"], p["black_player_id"], p["result"])
                for p in history
                if not p["is_bye"] and p["result"] in ("1-0", "0-1", "1/2-1/2")
            ]
            updates = rate_tournament_glicko2(glicko_players, played_games)

            for tp_id, upd in updates.items():
                uid = tp_to_uid[tp_id]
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
                    """,
                    (event_id, uid, upd.rating_before, upd.rd_before, upd.rating_after, upd.rd_after, upd.volatility_after, upd.games_played, upd.score),
                )

            cur.execute(
                "UPDATE tournament_configs SET ratings_applied = TRUE, ratings_applied_at = NOW() WHERE event_id = %s",
                (event_id,),
            )

            standings = compute_standings(seeded, history)
            conn.commit()

            print("\n=== FINAL 5-ROUND STANDINGS & GLICKO-2 RATINGS (temp) ===")
            print(f"{'Rank':<5} {'Name':<18} {'Score':<6} {'Games':<6} {'Before':<8} {'After':<10} {'RD (internal)'}")
            for row in standings:
                upd = updates.get(row["player_id"])
                before_str = f"{round(upd.rating_before)}?" if upd else "-"
                after_str = format_iitk_rating(upd.rating_after, upd.rd_after) if upd else "-"
                rd_str = f"{upd.rd_after:.1f}" if upd else "-"
                print(f"{row['rank']:<5} {row['name']:<18} {row['points']:<6} {row['games_played']:<6} {before_str:<8} {after_str:<10} {rd_str}")

    finally:
        conn.close()


if __name__ == "__main__":
    main()
