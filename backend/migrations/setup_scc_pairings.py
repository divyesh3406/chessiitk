"""
Idempotent migration + seed script for:
1. Applying 006_tournament_pairings.sql
2. Creating the 'SCC' event (2026-12-27 to 2026-12-28) with blank/default fields
3. Creating 12 dummy IITK registrations for SCC in users + event_registrations
4. Syncing registrations into tournament_players with FIDE seeding
5. Generating Round 1 (with sample results) and Round 2 (current round) via Official FIDE Dutch System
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
from fide_pairing import PlayerRecord, generate_fide_pairings, seed_players


DUMMY_PLAYERS = [
    {"name": "Aarav Kulkarni", "roll_no": "220014", "email": "scc_dummy_01@iitk.ac.in", "secondary": "scc_dummy_01@example.com", "chess": "aarav_k_iitk", "contact": "9000000001", "rating": 1920, "title": "FM"},
    {"name": "Vivaan Deshmukh", "roll_no": "230188", "email": "scc_dummy_02@iitk.ac.in", "secondary": "scc_dummy_02@example.com", "chess": "vivaan_d_iitk", "contact": "9000000002", "rating": 1815, "title": ""},
    {"name": "Ishaan Chatterjee", "roll_no": "210412", "email": "scc_dummy_03@iitk.ac.in", "secondary": "scc_dummy_03@example.com", "chess": "ishaan_c_iitk", "contact": "9000000003", "rating": 1760, "title": ""},
    {"name": "Ananya Iyer", "roll_no": "240095", "email": "scc_dummy_04@iitk.ac.in", "secondary": "scc_dummy_04@example.com", "chess": "ananya_i_iitk", "contact": "9000000004", "rating": 1690, "title": "WCM"},
    {"name": "Rohan Malhotra", "roll_no": "230731", "email": "scc_dummy_05@iitk.ac.in", "secondary": "scc_dummy_05@example.com", "chess": "rohan_m_iitk", "contact": "9000000005", "rating": 1625, "title": ""},
    {"name": "Kabir Verma", "roll_no": "240519", "email": "scc_dummy_06@iitk.ac.in", "secondary": "scc_dummy_06@example.com", "chess": "kabir_v_iitk", "contact": "9000000006", "rating": 1570, "title": ""},
    {"name": "Meera Nair", "roll_no": "220640", "email": "scc_dummy_07@iitk.ac.in", "secondary": "scc_dummy_07@example.com", "chess": "meera_n_iitk", "contact": "9000000007", "rating": 1510, "title": ""},
    {"name": "Siddharth Joshi", "roll_no": "250112", "email": "scc_dummy_08@iitk.ac.in", "secondary": "scc_dummy_08@example.com", "chess": "sid_j_iitk", "contact": "9000000008", "rating": 1445, "title": ""},
    {"name": "Tanvi Bansal", "roll_no": "240877", "email": "scc_dummy_09@iitk.ac.in", "secondary": "scc_dummy_09@example.com", "chess": "tanvi_b_iitk", "contact": "9000000009", "rating": 1390, "title": ""},
    {"name": "Devansh Agarwal", "roll_no": "250344", "email": "scc_dummy_10@iitk.ac.in", "secondary": "scc_dummy_10@example.com", "chess": "devansh_a_iitk", "contact": "9000000010", "rating": 1310, "title": ""},
    {"name": "Pranav Saxena", "roll_no": "250608", "email": "scc_dummy_11@iitk.ac.in", "secondary": "scc_dummy_11@example.com", "chess": "pranav_s_iitk", "contact": "9000000011", "rating": 0, "title": ""},
    {"name": "Rhea Kapoor", "roll_no": "240261", "email": "scc_dummy_12@iitk.ac.in", "secondary": "scc_dummy_12@example.com", "chess": "rhea_k_iitk", "contact": "9000000012", "rating": 0, "title": ""},
]


def main():
    migration_sql = (BACKEND_DIR / "migrations" / "006_tournament_pairings.sql").read_text(encoding="utf-8")
    dummy_pw_hash = bcrypt.hashpw(b"DummySCCPlayer!2026", bcrypt.gensalt()).decode("utf-8")

    conn = get_db_connection()
    try:
        with conn.cursor() as cur:
            # 1. Apply schema migration
            cur.execute(migration_sql)
            print("Applied 006_tournament_pairings.sql")

            # 2. Ensure SCC event exists
            cur.execute(
                "SELECT id FROM events WHERE title = %s AND event_date = %s",
                ("SCC", "2026-12-27"),
            )
            row = cur.fetchone()
            if row:
                scc_event_id = row[0]
                print(f"Found existing SCC event id={scc_event_id}")
            else:
                cur.execute(
                    """
                    INSERT INTO events (
                        title, event_type, short_description, event_briefing,
                        event_date, event_time, location, format, register_link, event_end_date
                    )
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                    RETURNING id
                    """,
                    ("SCC", "Tournament", None, None, "2026-12-27", "TBA", None, None, None, "2026-12-28"),
                )
                scc_event_id = cur.fetchone()[0]
                print(f"Created SCC event id={scc_event_id}")

            # 3. Ensure dummy users & event_registrations
            for p in DUMMY_PLAYERS:
                cur.execute("SELECT id FROM users WHERE LOWER(email) = LOWER(%s)", (p["email"],))
                u_row = cur.fetchone()
                if u_row:
                    user_id = u_row[0]
                else:
                    cur.execute(
                        """
                        INSERT INTO users (
                            email, chess_username, password_hash, is_admin,
                            name, roll_no, contact, secondary_email, gender
                        )
                        VALUES (%s, %s, %s, FALSE, %s, %s, %s, %s, %s)
                        RETURNING id
                        """,
                        (
                            p["email"],
                            p["chess"],
                            dummy_pw_hash,
                            p["name"],
                            p["roll_no"],
                            p["contact"],
                            p["secondary"],
                            "Other",
                        ),
                    )
                    user_id = cur.fetchone()[0]

                cur.execute(
                    """
                    INSERT INTO event_registrations (event_id, user_id, email, name, roll_no, contact, remarks)
                    VALUES (%s, %s, %s, %s, %s, %s, %s)
                    ON CONFLICT (event_id, user_id) DO NOTHING
                    """,
                    (scc_event_id, user_id, p["email"], p["name"], p["roll_no"], p["contact"], "Dummy SCC registration"),
                )
            print("Ensured 12 dummy registrations in event_registrations.")

            # 4. Ensure tournament_configs
            cur.execute(
                """
                INSERT INTO tournament_configs (event_id, system_type, total_rounds, current_round, initial_color, status)
                VALUES (%s, 'fide_dutch', 5, 0, 'W', 'setup')
                ON CONFLICT (event_id) DO NOTHING
                """,
                (scc_event_id,),
            )

            # 5. Sync registrations into tournament_players with ratings/titles
            rating_by_email = {p["email"].lower(): (p["rating"], p["title"]) for p in DUMMY_PLAYERS}
            cur.execute(
                """
                SELECT er.user_id, er.name, er.roll_no, er.email, COALESCE(u.chess_username, '')
                FROM event_registrations er
                LEFT JOIN users u ON u.id = er.user_id
                WHERE er.event_id = %s
                """,
                (scc_event_id,),
            )
            for uid, name, roll_no, email, chess_u in cur.fetchall():
                rtg, title = rating_by_email.get(email.lower(), (0, ""))
                cur.execute(
                    "SELECT id FROM tournament_players WHERE event_id = %s AND user_id = %s",
                    (scc_event_id, uid),
                )
                if not cur.fetchone():
                    cur.execute(
                        """
                        INSERT INTO tournament_players
                            (event_id, user_id, name, roll_no, email, chess_username, rating, title)
                        VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                        """,
                        (scc_event_id, uid, name, roll_no, email, chess_u, rtg, title),
                    )

            # 6. Check if rounds already exist; if not, seed and generate Round 1 (completed) + Round 2 (current)
            cur.execute("SELECT COUNT(*) FROM tournament_rounds WHERE event_id = %s", (scc_event_id,))
            if cur.fetchone()[0] == 0:
                cur.execute(
                    "SELECT id, name, roll_no, chess_username, rating, title, seed_no, is_active FROM tournament_players WHERE event_id = %s",
                    (scc_event_id,),
                )
                records = [
                    PlayerRecord(
                        id=r[0], name=r[1], roll_no=r[2], chess_username=r[3],
                        rating=r[4], title=r[5], seed_no=r[6], is_active=r[7],
                    )
                    for r in cur.fetchall()
                ]
                seeded = seed_players(records)
                for sp in seeded:
                    cur.execute("UPDATE tournament_players SET seed_no = %s WHERE id = %s", (sp.seed_no, sp.id))

                # Round 1
                r1_boards = generate_fide_pairings(seeded, [], round_number=1, initial_color="W")
                cur.execute(
                    "INSERT INTO tournament_rounds (event_id, round_number, status, completed_at) VALUES (%s, 1, 'completed', NOW())",
                    (scc_event_id,),
                )
                r1_sample_results = ["1-0", "0-1", "1-0", "1/2-1/2", "1-0", "0-1"]
                r1_history = []
                for idx, pb in enumerate(r1_boards):
                    res = r1_sample_results[idx] if idx < len(r1_sample_results) else "1-0"
                    cur.execute(
                        """
                        INSERT INTO tournament_pairings
                            (event_id, round_number, board_number, white_player_id, black_player_id, result, is_bye)
                        VALUES (%s, 1, %s, %s, %s, %s, %s)
                        """,
                        (scc_event_id, pb.board_number, pb.white_player_id, pb.black_player_id, res, pb.is_bye),
                    )
                    r1_history.append({
                        "round_number": 1,
                        "board_number": pb.board_number,
                        "white_player_id": pb.white_player_id,
                        "black_player_id": pb.black_player_id,
                        "result": res,
                        "is_bye": pb.is_bye,
                    })

                # Round 2 (current active round)
                r2_boards = generate_fide_pairings(seeded, r1_history, round_number=2, initial_color="W")
                cur.execute(
                    "INSERT INTO tournament_rounds (event_id, round_number, status) VALUES (%s, 2, 'paired')",
                    (scc_event_id,),
                )
                for pb in r2_boards:
                    cur.execute(
                        """
                        INSERT INTO tournament_pairings
                            (event_id, round_number, board_number, white_player_id, black_player_id, result, is_bye)
                        VALUES (%s, 2, %s, %s, %s, %s, %s)
                        """,
                        (scc_event_id, pb.board_number, pb.white_player_id, pb.black_player_id, pb.result, pb.is_bye),
                    )

                cur.execute(
                    "UPDATE tournament_configs SET current_round = 2, status = 'ongoing', updated_at = NOW() WHERE event_id = %s",
                    (scc_event_id,),
                )
                print(f"Seeded Round 1 (completed) and Round 2 (current) for SCC event id={scc_event_id}")
            else:
                print("Rounds already exist for SCC; skipping round generation.")

        conn.commit()
        print("SCC setup completed successfully!")
    finally:
        conn.close()


if __name__ == "__main__":
    main()
