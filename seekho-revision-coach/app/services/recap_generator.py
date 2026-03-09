import json
from app.database import get_connection
from app.services.learner_model import get_learner_profile
from app.services.llm import chat

RECAP_PROMPT = """Generate a concise recap for a learner who just watched this video.

Video Title: {title}
Video Transcript:
{transcript}

Learner's mastery:
- Weak (mastery < 0.5): {weak_concepts}
- New (never tested): {new_concepts}
- Strong (mastery >= 0.5): {strong_concepts}

Generate exactly 3 bullet points. Focus on weak and new concepts. Each bullet under 20 words, simple language.

Return a JSON object:
{{
  "bullets": ["bullet 1", "bullet 2", "bullet 3"],
  "targeted_concepts": [
    {{"concept": "concept name", "status": "weak|new", "bullet_index": 0}}
  ]
}}

Return ONLY the JSON object."""


def generate_recap(learner_id: int, video_id: int) -> dict:
    conn = get_connection()
    cursor = conn.cursor()

    video = cursor.execute(
        "SELECT title, transcript, knowledge_map FROM videos WHERE id = ?",
        (video_id,),
    ).fetchone()

    if not video:
        conn.close()
        raise ValueError(f"Video {video_id} not found")

    concepts = cursor.execute(
        "SELECT id, name, importance FROM concepts WHERE video_id = ? ORDER BY importance DESC",
        (video_id,),
    ).fetchall()

    if not concepts:
        conn.close()
        raise ValueError(f"No concepts for video {video_id}. Process the video first.")

    profile = get_learner_profile(learner_id)

    weak = []
    new = []
    strong = []
    for c in concepts:
        mastery = profile.get(c["id"])
        if mastery is None:
            new.append(c["name"])
        elif mastery["effective_score"] < 0.5:
            weak.append(f"{c['name']} (mastery: {mastery['effective_score']:.2f})")
        else:
            strong.append(c["name"])

    prompt = RECAP_PROMPT.format(
        title=video["title"],
        transcript=video["transcript"][:3000],
        weak_concepts=", ".join(weak) if weak else "None",
        new_concepts=", ".join(new) if new else "None",
        strong_concepts=", ".join(strong) if strong else "None",
    )

    raw_text = chat(prompt, max_tokens=1024)
    result = json.loads(raw_text)
    conn.close()

    return {
        "bullets": result["bullets"],
        "targeted_concepts": result.get("targeted_concepts", []),
    }
