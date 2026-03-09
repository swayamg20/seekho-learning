import json
from app.database import get_connection
from app.services.llm import chat

EXTRACTION_PROMPT = """Analyze this video transcript and extract structured learning data.

Video: {title} | Topic: {topic} | Difficulty: {difficulty}

Transcript:
{transcript}

Extract as a JSON object:
{{
  "concepts": [
    {{
      "name": "short concept name",
      "topic": "sub-topic category",
      "importance": 1-5 (5 = core concept, 1 = minor detail),
      "difficulty_tier": 1-3 (1 = basic recall, 2 = understanding, 3 = application),
      "prerequisites": ["list of concept names from earlier videos that are needed"],
      "sample_questions": {{
        "level_1": [
          {{"question": "MCQ recognition question", "options": ["A", "B", "C", "D"], "correct_answer": "A"}}
        ],
        "level_2": [
          {{"question": "Short recall/explanation question", "correct_answer": "expected answer"}}
        ],
        "level_3": [
          {{"question": "Scenario-based application question", "correct_answer": "expected answer"}}
        ]
      }}
    }}
  ]
}}

Extract 4-8 concepts. 2 questions per difficulty level per concept. Keep concept names to 2-5 words.

Return ONLY the JSON object."""


def process_video(video_id: int) -> dict:
    conn = get_connection()
    cursor = conn.cursor()

    video = cursor.execute(
        "SELECT id, title, topic, difficulty, transcript FROM videos WHERE id = ?",
        (video_id,),
    ).fetchone()

    if not video:
        conn.close()
        raise ValueError(f"Video {video_id} not found")

    prompt = EXTRACTION_PROMPT.format(
        title=video["title"],
        topic=video["topic"],
        difficulty=video["difficulty"],
        transcript=video["transcript"],
    )

    raw_text = chat(prompt, max_tokens=4096)
    knowledge_map = json.loads(raw_text)

    # Clear old concepts for this video
    cursor.execute("DELETE FROM concepts WHERE video_id = ?", (video_id,))

    for concept in knowledge_map["concepts"]:
        cursor.execute(
            """INSERT INTO concepts (video_id, name, topic, difficulty_tier, prerequisites, importance, sample_questions)
               VALUES (?, ?, ?, ?, ?, ?, ?)""",
            (
                video_id,
                concept["name"],
                concept.get("topic", video["topic"]),
                concept["difficulty_tier"],
                json.dumps(concept.get("prerequisites", [])),
                concept.get("importance", 3),
                json.dumps(concept.get("sample_questions", {})),
            ),
        )

    cursor.execute(
        "UPDATE videos SET knowledge_map = ? WHERE id = ?",
        (json.dumps(knowledge_map), video_id),
    )

    conn.commit()
    conn.close()

    return knowledge_map


def process_all_videos() -> list[dict]:
    conn = get_connection()
    cursor = conn.cursor()
    videos = cursor.execute("SELECT id FROM videos").fetchall()
    conn.close()

    results = []
    for v in videos:
        km = process_video(v["id"])
        results.append({"video_id": v["id"], "concepts_extracted": len(km["concepts"])})
    return results
