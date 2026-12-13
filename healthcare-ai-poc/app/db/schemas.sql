CREATE TABLE IF NOT EXISTS users (
    user_id   TEXT PRIMARY KEY,
    name      TEXT NOT NULL,
    age       INTEGER,
    gender    TEXT,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS exercise_goals (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id      TEXT NOT NULL,
    goal_type    TEXT NOT NULL,
    target_value REAL,
    set_date     DATE,
    FOREIGN KEY (user_id) REFERENCES users(user_id)
);

CREATE TABLE IF NOT EXISTS daily_stats (
    id                INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id           TEXT NOT NULL,
    date              DATE NOT NULL,
    step_count        INTEGER DEFAULT 0,
    active_minutes    INTEGER DEFAULT 0,
    sedentary_minutes INTEGER DEFAULT 0,
    heart_rate_avg    REAL,
    sleep_hours       REAL,
    UNIQUE (user_id, date),
    FOREIGN KEY (user_id) REFERENCES users(user_id)
);

CREATE TABLE IF NOT EXISTS coaching_history (
    id                INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id           TEXT NOT NULL,
    date              DATE NOT NULL,
    plan_json         TEXT,
    completion_status TEXT DEFAULT 'pending',
    created_at        TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (user_id) REFERENCES users(user_id)
);

CREATE TABLE IF NOT EXISTS counseling_history (
    id        INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id   TEXT NOT NULL,
    timestamp TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    message   TEXT,
    response  TEXT,
    rating    INTEGER,
    FOREIGN KEY (user_id) REFERENCES users(user_id)
);
