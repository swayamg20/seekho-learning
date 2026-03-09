import json
from app.database import get_connection
from app.services.learner_model import get_learner_profile, update_mastery
from app.services.llm import chat

QUIZ_GENERATION_PROMPT = """Generate quiz questions for these concepts from the video "{title}".

Transcript (for context):
{transcript}

One question per concept at the specified difficulty:
{concept_specs}

Level 1 = MCQ (4 options), Level 2 = short answer (1-2 sentences), Level 3 = scenario/application.

Return a JSON array:
[
  {{
    "concept_id": <id>,
    "concept_name": "<name>",
    "difficulty_level": <1|2|3>,
    "question": "<question text>",
    "options": ["A", "B", "C", "D"] or null (null for level 2 and 3),
    "correct_answer": "<correct answer or option letter>"
  }}
]

Return ONLY the JSON array, no markdown fences or extra text."""


EVALUATION_PROMPT = """Evaluate this quiz answer.

Question: {question}
Correct Answer: {correct_answer}
Learner's Answer: {learner_answer}
Difficulty Level: {difficulty_level}

For MCQ, match exactly. For short answer/scenario, check if the core idea is correct.

Return a JSON object:
{{
  "correct": true or false,
  "explanation": "Brief explanation of why the answer is correct/incorrect (1-2 sentences)"
}}

Return ONLY the JSON object."""


def _determine_difficulty(mastery_score: float) -> int:
    if mastery_score < 0.3:
        return 1
    elif mastery_score < 0.7:
        return 2
    return 3


def generate_quiz(learner_id: int, video_id: int, num_questions: int = 3) -> list[dict]:
    conn = get_connection()
    cursor = conn.cursor()

    video = cursor.execute(
        "SELECT title, transcript FROM videos WHERE id = ?", (video_id,)
    ).fetchone()
    if not video:
        conn.close()
        raise ValueError(f"Video {video_id} not found")

    concepts = cursor.execute(
        "SELECT id, name, difficulty_tier FROM concepts WHERE video_id = ? ORDER BY importance DESC",
        (video_id,),
    ).fetchall()

    if not concepts:
        conn.close()
        raise ValueError(f"No concepts found for video {video_id}. Process the video first.")

    profile = get_learner_profile(learner_id)

    # Select top N concepts by importance, determine difficulty for each
    selected = concepts[:num_questions]
    concept_specs = []
    for c in selected:
        mastery = profile.get(c["id"], {}).get("effective_score", 0.0)
        difficulty = _determine_difficulty(mastery)
        concept_specs.append(
            f"- Concept ID: {c['id']}, Name: \"{c['name']}\", Target Difficulty: Level {difficulty}"
        )

    prompt = QUIZ_GENERATION_PROMPT.format(
        title=video["title"],
        transcript=video["transcript"][:2000],
        concept_specs="\n".join(concept_specs),
    )

    raw_text = chat(prompt, max_tokens=2048)
    questions = json.loads(raw_text)

    # Store quiz attempts
    result = []
    for q in questions:
        cursor.execute(
            """INSERT INTO quiz_attempts
               (learner_id, concept_id, question_text, difficulty_level, options, correct_answer)
               VALUES (?, ?, ?, ?, ?, ?)""",
            (
                learner_id,
                q["concept_id"],
                q["question"],
                q["difficulty_level"],
                json.dumps(q.get("options")) if q.get("options") else None,
                q["correct_answer"],
            ),
        )
        attempt_id = cursor.lastrowid

        concept_name = q.get("concept_name", "")
        if not concept_name:
            row = cursor.execute("SELECT name FROM concepts WHERE id = ?", (q["concept_id"],)).fetchone()
            concept_name = row["name"] if row else ""

        result.append({
            "quiz_attempt_id": attempt_id,
            "concept_id": q["concept_id"],
            "concept_name": concept_name,
            "question": q["question"],
            "options": q.get("options"),
            "difficulty_level": q["difficulty_level"],
        })

    conn.commit()
    conn.close()
    return result


def evaluate_answer(learner_id: int, quiz_attempt_id: int, learner_answer: str) -> dict:
    conn = get_connection()
    cursor = conn.cursor()

    attempt = cursor.execute(
        """SELECT qa.*, c.name as concept_name FROM quiz_attempts qa
           JOIN concepts c ON c.id = qa.concept_id
           WHERE qa.id = ? AND qa.learner_id = ?""",
        (quiz_attempt_id, learner_id),
    ).fetchone()

    if not attempt:
        conn.close()
        raise ValueError(f"Quiz attempt {quiz_attempt_id} not found")

    # For MCQ, do direct comparison
    if attempt["difficulty_level"] == 1 and attempt["options"]:
        normalized_answer = learner_answer.strip().upper()
        normalized_correct = attempt["correct_answer"].strip().upper()
        is_correct = normalized_answer == normalized_correct
        explanation = (
            f"Correct! The answer is {attempt['correct_answer']}."
            if is_correct
            else f"Incorrect. The correct answer is {attempt['correct_answer']}."
        )
    else:
        # Use LLM for evaluation
        eval_prompt = EVALUATION_PROMPT.format(
            question=attempt["question_text"],
            correct_answer=attempt["correct_answer"],
            learner_answer=learner_answer,
            difficulty_level=attempt["difficulty_level"],
        )

        raw_text = chat(eval_prompt, max_tokens=512)
        evaluation = json.loads(raw_text)
        is_correct = evaluation["correct"]
        explanation = evaluation["explanation"]

    # Update the quiz attempt record
    cursor.execute(
        "UPDATE quiz_attempts SET learner_answer = ?, correct = ? WHERE id = ?",
        (learner_answer, 1 if is_correct else 0, quiz_attempt_id),
    )
    conn.commit()
    conn.close()

    # Update mastery
    new_score = update_mastery(
        learner_id, attempt["concept_id"], is_correct, attempt["difficulty_level"]
    )

    return {
        "correct": is_correct,
        "explanation": explanation,
        "updated_mastery": round(new_score, 4),
        "concept_name": attempt["concept_name"],
    }
