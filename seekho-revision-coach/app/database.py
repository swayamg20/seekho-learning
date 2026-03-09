import sqlite3
import json
import os
from pathlib import Path

DB_PATH = os.environ.get("SEEKHO_DB_PATH", "seekho.db")


def get_connection() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH, timeout=30, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA busy_timeout=30000")
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


def init_db():
    conn = get_connection()
    cursor = conn.cursor()

    cursor.executescript("""
        CREATE TABLE IF NOT EXISTS videos (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            title TEXT NOT NULL,
            topic TEXT NOT NULL,
            difficulty TEXT NOT NULL,
            transcript TEXT NOT NULL,
            knowledge_map TEXT DEFAULT '{}',
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        );

        CREATE TABLE IF NOT EXISTS concepts (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            video_id INTEGER NOT NULL,
            name TEXT NOT NULL,
            topic TEXT NOT NULL,
            difficulty_tier INTEGER NOT NULL CHECK(difficulty_tier BETWEEN 1 AND 3),
            prerequisites TEXT DEFAULT '[]',
            importance INTEGER DEFAULT 3 CHECK(importance BETWEEN 1 AND 5),
            sample_questions TEXT DEFAULT '{}',
            FOREIGN KEY (video_id) REFERENCES videos(id)
        );

        CREATE TABLE IF NOT EXISTS learners (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        );

        CREATE TABLE IF NOT EXISTS concept_mastery (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            learner_id INTEGER NOT NULL,
            concept_id INTEGER NOT NULL,
            score REAL DEFAULT 0.0,
            last_tested TIMESTAMP,
            decay_rate REAL DEFAULT 0.05,
            memory_strength REAL DEFAULT 0.0,
            FOREIGN KEY (learner_id) REFERENCES learners(id),
            FOREIGN KEY (concept_id) REFERENCES concepts(id),
            UNIQUE(learner_id, concept_id)
        );

        CREATE TABLE IF NOT EXISTS quiz_attempts (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            learner_id INTEGER NOT NULL,
            concept_id INTEGER NOT NULL,
            question_text TEXT NOT NULL,
            difficulty_level INTEGER NOT NULL CHECK(difficulty_level BETWEEN 1 AND 3),
            options TEXT,
            correct_answer TEXT NOT NULL,
            learner_answer TEXT,
            correct INTEGER,
            timestamp TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (learner_id) REFERENCES learners(id),
            FOREIGN KEY (concept_id) REFERENCES concepts(id)
        );

        CREATE TABLE IF NOT EXISTS watch_history (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            learner_id INTEGER NOT NULL,
            video_id INTEGER NOT NULL,
            completion_pct REAL DEFAULT 0.0,
            timestamp TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (learner_id) REFERENCES learners(id),
            FOREIGN KEY (video_id) REFERENCES videos(id)
        );

        CREATE TABLE IF NOT EXISTS recall_schedule (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            learner_id INTEGER NOT NULL,
            concept_id INTEGER NOT NULL,
            scheduled_at TIMESTAMP NOT NULL,
            completed INTEGER DEFAULT 0,
            recall_correct INTEGER,
            question_text TEXT,
            correct_answer TEXT,
            FOREIGN KEY (learner_id) REFERENCES learners(id),
            FOREIGN KEY (concept_id) REFERENCES concepts(id)
        );

        CREATE INDEX IF NOT EXISTS idx_mastery_learner ON concept_mastery(learner_id);
        CREATE INDEX IF NOT EXISTS idx_quiz_learner ON quiz_attempts(learner_id);
        CREATE INDEX IF NOT EXISTS idx_watch_learner ON watch_history(learner_id);
        CREATE INDEX IF NOT EXISTS idx_recall_learner_schedule ON recall_schedule(learner_id, scheduled_at);
    """)

    conn.commit()
    conn.close()


def seed_videos():
    conn = get_connection()
    cursor = conn.cursor()

    existing = cursor.execute("SELECT COUNT(*) FROM videos").fetchone()[0]
    if existing > 0:
        conn.close()
        return

    seed_path = Path(__file__).parent / "seed_data" / "videos.json"
    with open(seed_path) as f:
        videos = json.load(f)

    for v in videos:
        cursor.execute(
            "INSERT INTO videos (title, topic, difficulty, transcript) VALUES (?, ?, ?, ?)",
            (v["title"], v["topic"], v["difficulty"], v["transcript"]),
        )

    conn.commit()
    conn.close()
