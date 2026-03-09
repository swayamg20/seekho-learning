import json
from datetime import datetime, timedelta, timezone
from app.database import get_connection
from app.services.learner_model import update_mastery
from app.services.llm import chat

RECALL_QUESTION_PROMPT = """Generate a short recall question for this concept. No MCQ — test if they remember.

Concept: {concept_name}
From video: {video_title}

Return a JSON object:
{{
  "question": "the question",
  "correct_answer": "expected answer in 1-2 sentences"
}}

Return ONLY the JSON object."""


def schedule_recall(learner_id: int, concept_id: int, base_time: datetime | None = None):
    conn = get_connection()
    cursor = conn.cursor()

    mastery = cursor.execute(
        "SELECT score, memory_strength FROM concept_mastery WHERE learner_id = ? AND concept_id = ?",
        (learner_id, concept_id),
    ).fetchone()

    if not mastery:
        conn.close()
        return

    score = mastery["score"]
    memory_strength = mastery["memory_strength"]

    # hours_until_recall = 24 * (1 + memory_strength) * mastery_score
    # Low mastery → ~24 hours, high mastery + strong memory → 48-72 hours
    hours = 24 * (1 + memory_strength) * max(score, 0.1)
    hours = max(6.0, min(168.0, hours))  # Clamp between 6h and 7 days

    now = base_time or datetime.now(timezone.utc)
    scheduled_at = now + timedelta(hours=hours)

    cursor.execute(
        """INSERT INTO recall_schedule (learner_id, concept_id, scheduled_at)
           VALUES (?, ?, ?)""",
        (learner_id, concept_id, scheduled_at.isoformat()),
    )

    conn.commit()
    conn.close()
    return {"concept_id": concept_id, "scheduled_in_hours": round(hours, 1)}


def get_due_recalls(learner_id: int, as_of: datetime | None = None) -> list[dict]:
    conn = get_connection()
    cursor = conn.cursor()

    now = (as_of or datetime.now(timezone.utc)).isoformat()

    due = cursor.execute(
        """SELECT rs.id, rs.concept_id, rs.question_text, rs.correct_answer,
                  c.name as concept_name, v.title as video_title
           FROM recall_schedule rs
           JOIN concepts c ON c.id = rs.concept_id
           JOIN videos v ON v.id = c.video_id
           WHERE rs.learner_id = ? AND rs.scheduled_at <= ? AND rs.completed = 0""",
        (learner_id, now),
    ).fetchall()

    results = []
    for d in due:
        # Generate question if not already stored
        if d["question_text"]:
            results.append({
                "recall_id": d["id"],
                "concept_name": d["concept_name"],
                "question": d["question_text"],
                "correct_answer": d["correct_answer"],
            })
        else:
            prompt = RECALL_QUESTION_PROMPT.format(
                concept_name=d["concept_name"],
                video_title=d["video_title"],
            )

            raw_text = chat(prompt, max_tokens=512)
            q_data = json.loads(raw_text)

            # Store the generated question
            cursor.execute(
                "UPDATE recall_schedule SET question_text = ?, correct_answer = ? WHERE id = ?",
                (q_data["question"], q_data["correct_answer"], d["id"]),
            )

            results.append({
                "recall_id": d["id"],
                "concept_name": d["concept_name"],
                "question": q_data["question"],
                "correct_answer": q_data["correct_answer"],
            })

    conn.commit()
    conn.close()
    return results


def complete_recall(learner_id: int, recall_id: int, learner_answer: str) -> dict:
    conn = get_connection()
    cursor = conn.cursor()

    recall = cursor.execute(
        """SELECT rs.*, c.name as concept_name FROM recall_schedule rs
           JOIN concepts c ON c.id = rs.concept_id
           WHERE rs.id = ? AND rs.learner_id = ?""",
        (recall_id, learner_id),
    ).fetchone()

    if not recall:
        conn.close()
        raise ValueError(f"Recall {recall_id} not found")

    eval_prompt = f"""Evaluate this recall answer:
Question: {recall['question_text']}
Expected Answer: {recall['correct_answer']}
Learner's Answer: {learner_answer}

Is the core idea correct? Return JSON: {{"correct": true/false, "explanation": "brief reason"}}
Return ONLY the JSON object."""

    raw_text = chat(eval_prompt, max_tokens=256)
    evaluation = json.loads(raw_text)
    is_correct = evaluation["correct"]

    # Mark recall as completed
    cursor.execute(
        "UPDATE recall_schedule SET completed = 1, recall_correct = ? WHERE id = ?",
        (1 if is_correct else 0, recall_id),
    )
    conn.commit()
    conn.close()

    # Update mastery with recall bonus
    new_score = update_mastery(
        learner_id, recall["concept_id"], is_correct, difficulty_level=2, is_recall=True
    )

    # Schedule next recall
    schedule_info = schedule_recall(learner_id, recall["concept_id"])

    return {
        "correct": is_correct,
        "explanation": evaluation["explanation"],
        "updated_mastery": round(new_score, 4),
        "next_recall_hours": schedule_info["scheduled_in_hours"] if schedule_info else 0,
    }
