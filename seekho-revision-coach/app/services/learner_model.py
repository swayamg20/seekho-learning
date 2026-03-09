import math
from datetime import datetime, timezone
from app.database import get_connection


def get_learner_profile(learner_id: int) -> dict:
    """Returns mastery scores with time-decay applied."""
    conn = get_connection()
    cursor = conn.cursor()

    rows = cursor.execute(
        """SELECT cm.concept_id, cm.score, cm.last_tested, cm.decay_rate,
                  cm.memory_strength, c.name as concept_name
           FROM concept_mastery cm
           JOIN concepts c ON c.id = cm.concept_id
           WHERE cm.learner_id = ?""",
        (learner_id,),
    ).fetchall()

    conn.close()
    now = datetime.now(timezone.utc)

    profile = {}
    for row in rows:
        hours_since = 0.0
        if row["last_tested"]:
            last = datetime.fromisoformat(row["last_tested"])
            if last.tzinfo is None:
                last = last.replace(tzinfo=timezone.utc)
            hours_since = (now - last).total_seconds() / 3600

        effective_score = row["score"] * math.exp(-row["decay_rate"] * hours_since)
        effective_score = max(0.0, min(1.0, effective_score))

        profile[row["concept_id"]] = {
            "concept_name": row["concept_name"],
            "raw_score": row["score"],
            "effective_score": round(effective_score, 4),
            "decay_rate": row["decay_rate"],
            "memory_strength": row["memory_strength"],
            "hours_since_tested": round(hours_since, 2),
        }

    return profile


def update_mastery(
    learner_id: int,
    concept_id: int,
    correct: bool,
    difficulty_level: int,
    is_recall: bool = False,
) -> float:
    conn = get_connection()
    cursor = conn.cursor()

    row = cursor.execute(
        "SELECT score, decay_rate, memory_strength FROM concept_mastery WHERE learner_id = ? AND concept_id = ?",
        (learner_id, concept_id),
    ).fetchone()

    if row:
        old_score = row["score"]
        decay_rate = row["decay_rate"]
        memory_strength = row["memory_strength"]
    else:
        old_score = 0.0
        decay_rate = 0.05
        memory_strength = 0.0

    if correct:
        boost = 0.1 * difficulty_level
        if is_recall:
            boost *= 1.3  # Spaced repetition bonus
        new_score = old_score + boost
        decay_rate = max(0.005, decay_rate * 0.8)  # Memory consolidating
        memory_strength = min(5.0, memory_strength + 0.3 * difficulty_level)
    else:
        penalty = 0.05 * (4 - difficulty_level)
        new_score = old_score - penalty
        decay_rate = min(0.1, decay_rate * 1.1)  # Faster forgetting
        memory_strength = max(0.0, memory_strength - 0.1)

    new_score = max(0.0, min(1.0, new_score))
    now = datetime.now(timezone.utc).isoformat()

    if row:
        cursor.execute(
            """UPDATE concept_mastery
               SET score = ?, last_tested = ?, decay_rate = ?, memory_strength = ?
               WHERE learner_id = ? AND concept_id = ?""",
            (new_score, now, decay_rate, memory_strength, learner_id, concept_id),
        )
    else:
        cursor.execute(
            """INSERT INTO concept_mastery (learner_id, concept_id, score, last_tested, decay_rate, memory_strength)
               VALUES (?, ?, ?, ?, ?, ?)""",
            (learner_id, concept_id, new_score, now, decay_rate, memory_strength),
        )

    conn.commit()
    conn.close()
    return new_score


def get_learning_velocity(learner_id: int) -> float:
    # weighted average of recent quiz accuracy (last 20 attempts)
    conn = get_connection()
    cursor = conn.cursor()

    attempts = cursor.execute(
        """SELECT correct, difficulty_level FROM quiz_attempts
           WHERE learner_id = ?
           ORDER BY timestamp DESC LIMIT 20""",
        (learner_id,),
    ).fetchall()

    conn.close()

    if not attempts:
        return 0.5  # Default

    weighted_sum = 0.0
    weight_total = 0.0
    for a in attempts:
        weight = a["difficulty_level"] / 3.0
        weighted_sum += (1.0 if a["correct"] else 0.0) * weight
        weight_total += weight

    return round(weighted_sum / weight_total, 4) if weight_total > 0 else 0.5


def initialize_mastery_for_video(learner_id: int, video_id: int):
    conn = get_connection()
    cursor = conn.cursor()

    concepts = cursor.execute(
        "SELECT id FROM concepts WHERE video_id = ?", (video_id,)
    ).fetchall()

    now = datetime.now(timezone.utc).isoformat()
    for c in concepts:
        existing = cursor.execute(
            "SELECT id FROM concept_mastery WHERE learner_id = ? AND concept_id = ?",
            (learner_id, c["id"]),
        ).fetchone()
        if not existing:
            cursor.execute(
                """INSERT INTO concept_mastery (learner_id, concept_id, score, last_tested, decay_rate, memory_strength)
                   VALUES (?, ?, 0.1, ?, 0.05, 0.0)""",
                (learner_id, c["id"], now),
            )

    conn.commit()
    conn.close()
