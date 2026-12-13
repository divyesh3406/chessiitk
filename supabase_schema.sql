-- Supabase PostgreSQL Database Schema for Chess Club IITK

-- Drop existing tables if they exist to allow clean replay
DROP TABLE IF EXISTS blogs CASCADE;
DROP TABLE IF EXISTS pending_otps CASCADE;
DROP TABLE IF EXISTS site_config CASCADE;
DROP TABLE IF EXISTS events CASCADE;
DROP TABLE IF EXISTS featured_carousel CASCADE;
DROP TABLE IF EXISTS gallery CASCADE;
DROP TABLE IF EXISTS users CASCADE;
DROP TABLE IF EXISTS security_rate_limits CASCADE;
DROP TABLE IF EXISTS event_registrations CASCADE;
DROP TABLE IF EXISTS "lolEntries" CASCADE;
DROP TABLE IF EXISTS alumni_requests CASCADE;
DROP TABLE IF EXISTS admin_logs CASCADE;


-- 1. Users Table
CREATE TABLE users (
    id SERIAL PRIMARY KEY,
    email varchar(255) NOT NULL UNIQUE,
    chess_username varchar(100) NOT NULL,
    password_hash varchar(255) NOT NULL,
    created_at timestamp DEFAULT CURRENT_TIMESTAMP,
    token_version integer NOT NULL DEFAULT 0,
    is_admin boolean DEFAULT FALSE,
    name varchar(255) NOT NULL DEFAULT 'Grandmaster Apprentice',
    roll_no varchar(50) NOT NULL DEFAULT 'XXXXXX',
    contact varchar(20) NOT NULL DEFAULT '0000000000',
    avatar text,
    secondary_email varchar(255) NOT NULL,
    gender varchar(30),
    iitk_rating double precision NOT NULL DEFAULT 1000.0,
    iitk_rd double precision NOT NULL DEFAULT 350.0,
    iitk_volatility double precision NOT NULL DEFAULT 0.06,
    iitk_games_played integer NOT NULL DEFAULT 0
);

-- 2. Pending OTPs Table
CREATE TABLE pending_otps (
    email varchar(255) PRIMARY KEY,
    otp varchar(6) NOT NULL,
    attempts integer NOT NULL DEFAULT 0,
    created_at timestamp DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE security_rate_limits (
    rate_key text PRIMARY KEY,
    window_started_at timestamptz NOT NULL DEFAULT CURRENT_TIMESTAMP,
    attempts integer NOT NULL DEFAULT 0 CHECK (attempts >= 0)
);

CREATE INDEX security_rate_limits_window_idx ON security_rate_limits (window_started_at);

CREATE TABLE alumni_requests (
    id BIGSERIAL PRIMARY KEY,
    name VARCHAR(255) NOT NULL,
    email VARCHAR(255) NOT NULL,
    roll_no VARCHAR(50),
    graduation_year VARCHAR(20),
    chess_username VARCHAR(100),
    contact VARCHAR(20),
    notes VARCHAR(2000),
    gender VARCHAR(30),
    status VARCHAR(20) NOT NULL DEFAULT 'pending'
        CHECK (status IN ('pending', 'approved', 'rejected')),
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE UNIQUE INDEX users_email_lower_unique ON users (LOWER(email));
CREATE UNIQUE INDEX users_chess_username_lower_unique ON users (LOWER(chess_username));
CREATE UNIQUE INDEX users_secondary_email_lower_unique ON users (LOWER(secondary_email));
CREATE UNIQUE INDEX alumni_one_pending_request_per_email
    ON alumni_requests (LOWER(email)) WHERE status = 'pending';

-- 3. Site Config Table
CREATE TABLE site_config (
    config_key varchar(50) PRIMARY KEY,
    config_value text
);

-- 4. Featured Carousel Table
CREATE TABLE featured_carousel (
    id SERIAL PRIMARY KEY,
    image_url varchar(500) NOT NULL
);

-- 5. Events Table
CREATE TABLE events (
    id SERIAL PRIMARY KEY,
    title varchar(255) NOT NULL,
    event_type varchar(50) NOT NULL,
    short_description varchar(500) DEFAULT NULL,
    event_briefing text,
    event_date date NOT NULL,
    event_time varchar(100) NOT NULL,
    location varchar(255) DEFAULT NULL,
    format varchar(255) DEFAULT NULL,
    register_link varchar(500) DEFAULT NULL,
    event_end_date date DEFAULT NULL,
    registration_deadline timestamptz DEFAULT NULL,
    is_rated boolean NOT NULL DEFAULT TRUE,
    created_at timestamp DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE event_registrations (
    id BIGSERIAL PRIMARY KEY,
    event_id INTEGER NOT NULL REFERENCES events(id) ON DELETE CASCADE,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    email VARCHAR(255) NOT NULL,
    name VARCHAR(255) NOT NULL,
    roll_no VARCHAR(50) NOT NULL,
    contact VARCHAR(20) NOT NULL,
    remarks VARCHAR(2000) NOT NULL DEFAULT '',
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE (event_id, user_id)
);

CREATE TABLE "lolEntries" (
    id SERIAL PRIMARY KEY,
    event_id INTEGER NOT NULL REFERENCES events(id) ON DELETE CASCADE,
    email VARCHAR(255) NOT NULL REFERENCES users(email) ON DELETE CASCADE,
    name VARCHAR(255) NOT NULL,
    roll_no VARCHAR(50) NOT NULL,
    chess_username VARCHAR(100) NOT NULL,
    contact VARCHAR(20) NOT NULL,
    secondary_email VARCHAR(255) NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE (event_id, email)
);

-- 6. Gallery Table
CREATE TABLE gallery (
    id SERIAL PRIMARY KEY,
    image_url varchar(512) NOT NULL,
    category varchar(50) NOT NULL,
    album_type varchar(50) NOT NULL,
    title varchar(255) DEFAULT NULL,
    description text,
    created_at timestamp DEFAULT CURRENT_TIMESTAMP
);

-- 7. Blogs Table (depends on users.email)
CREATE TABLE blogs (
    id SERIAL PRIMARY KEY,
    title varchar(255) NOT NULL,
    subtitle varchar(500) DEFAULT NULL,
    content text NOT NULL,
    cover_image text,
    author_email varchar(255) NOT NULL REFERENCES users(email) ON DELETE CASCADE,
    created_at timestamp DEFAULT CURRENT_TIMESTAMP,
    updated_at timestamp DEFAULT CURRENT_TIMESTAMP,
    author_name varchar(255) DEFAULT NULL,
    author_position varchar(255) DEFAULT NULL
);

-- Trigger to automatically update updated_at on blogs update
CREATE OR REPLACE FUNCTION update_updated_at_column()
RETURNS TRIGGER AS $$
BEGIN
    NEW.updated_at = NOW();
    RETURN NEW;
END;
$$ language 'plpgsql';

CREATE TRIGGER update_blogs_updated_at
    BEFORE UPDATE ON blogs
    FOR EACH ROW
    EXECUTE FUNCTION update_updated_at_column();

-- 8. Admin Logs Table
CREATE TABLE admin_logs (
    id BIGSERIAL PRIMARY KEY,
    admin_email VARCHAR(255) NOT NULL,
    action VARCHAR(255) NOT NULL,
    details TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
);

-- Enable Row Level Security (RLS) on all tables to secure them from client-side anon API access
ALTER TABLE users ENABLE ROW LEVEL SECURITY;
ALTER TABLE pending_otps ENABLE ROW LEVEL SECURITY;
ALTER TABLE site_config ENABLE ROW LEVEL SECURITY;
ALTER TABLE featured_carousel ENABLE ROW LEVEL SECURITY;
ALTER TABLE events ENABLE ROW LEVEL SECURITY;
ALTER TABLE gallery ENABLE ROW LEVEL SECURITY;
ALTER TABLE blogs ENABLE ROW LEVEL SECURITY;
ALTER TABLE security_rate_limits ENABLE ROW LEVEL SECURITY;
ALTER TABLE event_registrations ENABLE ROW LEVEL SECURITY;
ALTER TABLE "lolEntries" ENABLE ROW LEVEL SECURITY;
ALTER TABLE alumni_requests ENABLE ROW LEVEL SECURITY;
ALTER TABLE admin_logs ENABLE ROW LEVEL SECURITY;

-- IITK Grand Swiss Event Registrations
CREATE TABLE IF NOT EXISTS "grandSwissEntries" (
    id SERIAL PRIMARY KEY,
    event_id INTEGER REFERENCES events(id) ON DELETE CASCADE,
    email VARCHAR(255) NOT NULL REFERENCES users(email) ON DELETE CASCADE,
    name VARCHAR(255) NOT NULL,
    roll_no VARCHAR(50) NOT NULL,
    chess_username VARCHAR(100) NOT NULL,
    contact VARCHAR(20) NOT NULL,
    secondary_email VARCHAR(255) DEFAULT '',
    created_at TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP
);

CREATE UNIQUE INDEX IF NOT EXISTS grand_swiss_entries_event_email_unique
    ON "grandSwissEntries" (COALESCE(event_id, 0), LOWER(email));

ALTER TABLE "grandSwissEntries" ENABLE ROW LEVEL SECURITY;

-- Tournament Pairing System Tables
CREATE TABLE IF NOT EXISTS tournament_configs (
    id SERIAL PRIMARY KEY,
    event_id INTEGER NOT NULL UNIQUE REFERENCES events(id) ON DELETE CASCADE,
    system_type VARCHAR(30) NOT NULL DEFAULT 'fide_dutch',
    total_rounds INTEGER NOT NULL DEFAULT 5 CHECK (total_rounds >= 1 AND total_rounds <= 20),
    current_round INTEGER NOT NULL DEFAULT 0 CHECK (current_round >= 0),
    initial_color VARCHAR(1) NOT NULL DEFAULT 'W' CHECK (initial_color IN ('W', 'B')),
    status VARCHAR(20) NOT NULL DEFAULT 'setup' CHECK (status IN ('setup', 'ongoing', 'completed')),
    ratings_applied BOOLEAN NOT NULL DEFAULT FALSE,
    ratings_applied_at TIMESTAMPTZ DEFAULT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS tournament_players (
    id SERIAL PRIMARY KEY,
    event_id INTEGER NOT NULL REFERENCES events(id) ON DELETE CASCADE,
    user_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
    name VARCHAR(255) NOT NULL,
    roll_no VARCHAR(50) NOT NULL DEFAULT '',
    email VARCHAR(255) NOT NULL DEFAULT '',
    chess_username VARCHAR(100) NOT NULL DEFAULT '',
    rating INTEGER NOT NULL DEFAULT 0,
    fide_id VARCHAR(50) NOT NULL DEFAULT '',
    title VARCHAR(10) NOT NULL DEFAULT '',
    seed_no INTEGER NOT NULL DEFAULT 0,
    is_active BOOLEAN NOT NULL DEFAULT TRUE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE UNIQUE INDEX IF NOT EXISTS tournament_players_event_user_unique
    ON tournament_players (event_id, user_id)
    WHERE user_id IS NOT NULL;

CREATE UNIQUE INDEX IF NOT EXISTS tournament_players_event_email_unique
    ON tournament_players (event_id, LOWER(email))
    WHERE email <> '';

CREATE TABLE IF NOT EXISTS tournament_rounds (
    id SERIAL PRIMARY KEY,
    event_id INTEGER NOT NULL REFERENCES events(id) ON DELETE CASCADE,
    round_number INTEGER NOT NULL CHECK (round_number >= 1),
    status VARCHAR(20) NOT NULL DEFAULT 'paired' CHECK (status IN ('paired', 'completed')),
    paired_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    completed_at TIMESTAMPTZ DEFAULT NULL,
    UNIQUE (event_id, round_number)
);

CREATE TABLE IF NOT EXISTS tournament_pairings (
    id SERIAL PRIMARY KEY,
    event_id INTEGER NOT NULL REFERENCES events(id) ON DELETE CASCADE,
    round_number INTEGER NOT NULL CHECK (round_number >= 1),
    board_number INTEGER NOT NULL CHECK (board_number >= 1),
    white_player_id INTEGER NOT NULL REFERENCES tournament_players(id) ON DELETE CASCADE,
    black_player_id INTEGER REFERENCES tournament_players(id) ON DELETE CASCADE,
    result VARCHAR(20) NOT NULL DEFAULT '*'
        CHECK (result IN ('*', '1-0', '0-1', '1/2-1/2', '1-0F', '0-1F', '0-0F', 'BYE', 'HALF_BYE', 'ZERO_BYE')),
    is_bye BOOLEAN NOT NULL DEFAULT FALSE,
    notes VARCHAR(255) NOT NULL DEFAULT '',
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE (event_id, round_number, board_number)
);

ALTER TABLE tournament_configs ENABLE ROW LEVEL SECURITY;
ALTER TABLE tournament_players ENABLE ROW LEVEL SECURITY;
ALTER TABLE tournament_rounds ENABLE ROW LEVEL SECURITY;
ALTER TABLE tournament_pairings ENABLE ROW LEVEL SECURITY;

CREATE TABLE IF NOT EXISTS tournament_rating_history (
    id SERIAL PRIMARY KEY,
    event_id INTEGER NOT NULL REFERENCES events(id) ON DELETE CASCADE,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    rating_before DOUBLE PRECISION NOT NULL,
    rd_before DOUBLE PRECISION NOT NULL,
    rating_after DOUBLE PRECISION NOT NULL,
    rd_after DOUBLE PRECISION NOT NULL,
    volatility_after DOUBLE PRECISION NOT NULL,
    games_played INTEGER NOT NULL,
    score DOUBLE PRECISION NOT NULL,
    applied_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE (event_id, user_id)
);

ALTER TABLE tournament_rating_history ENABLE ROW LEVEL SECURITY;


