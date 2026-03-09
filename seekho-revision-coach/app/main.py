from pathlib import Path
from dotenv import load_dotenv

load_dotenv()

from fastapi import FastAPI, HTTPException
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse
from contextlib import asynccontextmanager
from app.database import init_db, seed_videos, get_connection
from app.models import (
    LearnerCreate,
    LearnerOut,
    SessionStartRequest,
    RecapOut,
    QuizQuestion,
    QuizAnswerRequest,
    QuizEvaluation,
    RecommendationOut,
    RecallQuestion,
    RecallAnswerRequest,
    RecallEvaluation,
    LearnerMetrics,
    MasterySnapshot,
    ComparisonMetrics,
)
from app.services.content_processor import process_video, process_all_videos
from app.services.learner_model import (
    get_learner_profile,
    get_learning_velocity,
    initialize_mastery_for_video,
)
from app.services.quiz_engine import generate_quiz, evaluate_answer
from app.services.recap_generator import generate_recap
from app.services.recommender import recommend_next
from app.services.recall_scheduler import get_due_recalls, complete_recall, schedule_recall


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    seed_videos()
    yield


app = FastAPI(title="Seekho AI Coach", lifespan=lifespan)

STATIC_DIR = Path(__file__).parent / "static"
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")


@app.get("/")
def serve_ui():
    return FileResponse(STATIC_DIR / "index.html")

@app.get("/api/videos")
def list_videos():
    conn = get_connection()
    rows = conn.execute(
        "SELECT id, title, topic, difficulty, knowledge_map FROM videos ORDER BY id"
    ).fetchall()
    conn.close()
    return [
        {
            "id": r["id"],
            "title": r["title"],
            "topic": r["topic"],
            "difficulty": r["difficulty"],
            "processed": r["knowledge_map"] != "{}",
        }
        for r in rows
    ]

@app.get("/api/learners")
def list_learners():
    conn = get_connection()
    rows = conn.execute("SELECT id, name FROM learners ORDER BY id").fetchall()
    conn.close()
    return [{"id": r["id"], "name": r["name"]} for r in rows]


@app.post("/api/videos/process/{video_id}")
def api_process_video(video_id: int):
    try:
        km = process_video(video_id)
        return {"video_id": video_id, "concepts_extracted": len(km["concepts"]), "knowledge_map": km}
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))


@app.post("/api/videos/process-all")
def api_process_all_videos():
    results = process_all_videos()
    return {"processed": results}



@app.post("/api/learners", response_model=LearnerOut)
def create_learner(data: LearnerCreate):
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute("INSERT INTO learners (name) VALUES (?)", (data.name,))
    learner_id = cursor.lastrowid
    conn.commit()
    conn.close()
    return LearnerOut(id=learner_id, name=data.name)


@app.get("/api/learners/{learner_id}", response_model=LearnerOut)
def get_learner(learner_id: int):
    conn = get_connection()
    row = conn.execute("SELECT id, name FROM learners WHERE id = ?", (learner_id,)).fetchone()
    conn.close()
    if not row:
        raise HTTPException(status_code=404, detail="Learner not found")
    return LearnerOut(id=row["id"], name=row["name"])




@app.post("/api/session/start")
def start_session(data: SessionStartRequest):
    conn = get_connection()
    cursor = conn.cursor()

    learner = cursor.execute("SELECT id FROM learners WHERE id = ?", (data.learner_id,)).fetchone()
    if not learner:
        conn.close()
        raise HTTPException(status_code=404, detail="Learner not found")

    video = cursor.execute("SELECT id, title FROM videos WHERE id = ?", (data.video_id,)).fetchone()
    if not video:
        conn.close()
        raise HTTPException(status_code=404, detail="Video not found")

    cursor.execute(
        "INSERT INTO watch_history (learner_id, video_id, completion_pct) VALUES (?, ?, ?)",
        (data.learner_id, data.video_id, data.completion_pct),
    )
    conn.commit()
    conn.close()

    initialize_mastery_for_video(data.learner_id, data.video_id)

    recap = generate_recap(data.learner_id, data.video_id)

    quiz_questions = generate_quiz(data.learner_id, data.video_id)

    conn = get_connection()
    concepts = conn.execute(
        "SELECT id FROM concepts WHERE video_id = ?", (data.video_id,)
    ).fetchall()
    conn.close()

    for c in concepts:
        schedule_recall(data.learner_id, c["id"])

    return {
        "video_title": video["title"],
        "recap": recap,
        "quiz": quiz_questions,
        "message": f"Revision session started for '{video['title']}'",
    }




@app.post("/api/quiz/answer", response_model=QuizEvaluation)
def answer_quiz(data: QuizAnswerRequest):
    try:
        result = evaluate_answer(
            learner_id=_get_learner_from_attempt(data.quiz_attempt_id),
            quiz_attempt_id=data.quiz_attempt_id,
            learner_answer=data.learner_answer,
        )
        return QuizEvaluation(**result)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))


def _get_learner_from_attempt(attempt_id: int) -> int:
    conn = get_connection()
    row = conn.execute("SELECT learner_id FROM quiz_attempts WHERE id = ?", (attempt_id,)).fetchone()
    conn.close()
    if not row:
        raise ValueError(f"Quiz attempt {attempt_id} not found")
    return row["learner_id"]




@app.get("/api/recommend/{learner_id}")
def get_recommendation(learner_id: int):
    conn = get_connection()
    learner = conn.execute("SELECT id FROM learners WHERE id = ?", (learner_id,)).fetchone()
    conn.close()
    if not learner:
        raise HTTPException(status_code=404, detail="Learner not found")

    result = recommend_next(learner_id)
    if not result:
        return {"message": "No more videos to recommend. You've covered everything!"}
    return result



@app.get("/api/recall/{learner_id}")
def get_recalls(learner_id: int):
    conn = get_connection()
    learner = conn.execute("SELECT id FROM learners WHERE id = ?", (learner_id,)).fetchone()
    conn.close()
    if not learner:
        raise HTTPException(status_code=404, detail="Learner not found")

    recalls = get_due_recalls(learner_id)
    return {"due_recalls": recalls, "count": len(recalls)}


@app.post("/api/recall/answer", response_model=RecallEvaluation)
def answer_recall(data: RecallAnswerRequest):
    conn = get_connection()
    recall = conn.execute(
        "SELECT learner_id FROM recall_schedule WHERE id = ?", (data.recall_id,)
    ).fetchone()
    conn.close()
    if not recall:
        raise HTTPException(status_code=404, detail="Recall not found")

    try:
        result = complete_recall(recall["learner_id"], data.recall_id, data.learner_answer)
        return RecallEvaluation(**result)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))




@app.get("/api/metrics/{learner_id}", response_model=LearnerMetrics)
def get_metrics(learner_id: int):
    return _build_learner_metrics(learner_id)


@app.get("/api/metrics/comparison", response_model=ComparisonMetrics)
def get_comparison():
    conn = get_connection()
    learners = conn.execute("SELECT id FROM learners").fetchall()
    conn.close()

    all_metrics = [_build_learner_metrics(l["id"]) for l in learners]

    if not all_metrics:
        return ComparisonMetrics(learners=[], summary={})

    best = max(all_metrics, key=lambda m: m.average_mastery)
    worst = min(all_metrics, key=lambda m: m.average_mastery)

    summary = {
        "total_learners": len(all_metrics),
        "highest_mastery": {"learner": best.learner_name, "score": best.average_mastery},
        "lowest_mastery": {"learner": worst.learner_name, "score": worst.average_mastery},
        "avg_quiz_accuracy": round(
            sum(m.quiz_accuracy for m in all_metrics) / len(all_metrics), 4
        ),
        "avg_recall_completion": round(
            sum(m.recall_completion_rate for m in all_metrics) / len(all_metrics), 4
        ),
    }

    return ComparisonMetrics(learners=all_metrics, summary=summary)


def _build_learner_metrics(learner_id: int) -> LearnerMetrics:
    conn = get_connection()
    cursor = conn.cursor()

    learner = cursor.execute("SELECT id, name FROM learners WHERE id = ?", (learner_id,)).fetchone()
    if not learner:
        conn.close()
        raise HTTPException(status_code=404, detail="Learner not found")

    videos_watched = cursor.execute(
        "SELECT COUNT(DISTINCT video_id) as cnt FROM watch_history WHERE learner_id = ?",
        (learner_id,),
    ).fetchone()["cnt"]

    quiz_stats = cursor.execute(
        "SELECT COUNT(*) as total, SUM(CASE WHEN correct = 1 THEN 1 ELSE 0 END) as correct_count FROM quiz_attempts WHERE learner_id = ? AND correct IS NOT NULL",
        (learner_id,),
    ).fetchone()

    total_quizzes = quiz_stats["total"]
    correct_count = quiz_stats["correct_count"] or 0
    quiz_accuracy = round(correct_count / total_quizzes, 4) if total_quizzes > 0 else 0.0

    recall_stats = cursor.execute(
        """SELECT COUNT(*) as total,
                  SUM(CASE WHEN completed = 1 THEN 1 ELSE 0 END) as completed_count
           FROM recall_schedule WHERE learner_id = ?""",
        (learner_id,),
    ).fetchone()

    total_recalls = recall_stats["total"]
    completed_recalls = recall_stats["completed_count"] or 0
    recall_rate = round(completed_recalls / total_recalls, 4) if total_recalls > 0 else 0.0

    conn.close()

    profile = get_learner_profile(learner_id)
    snapshots = []
    for cid, data in profile.items():
        snapshots.append(
            MasterySnapshot(
                concept_id=cid,
                concept_name=data["concept_name"],
                raw_score=data["raw_score"],
                effective_score=data["effective_score"],
                memory_strength=data["memory_strength"],
                decay_rate=data["decay_rate"],
                hours_since_tested=data["hours_since_tested"],
            )
        )

    avg_mastery = round(
        sum(s.effective_score for s in snapshots) / len(snapshots), 4
    ) if snapshots else 0.0

    velocity = get_learning_velocity(learner_id)

    return LearnerMetrics(
        learner_id=learner_id,
        learner_name=learner["name"],
        total_videos_watched=videos_watched,
        total_quiz_attempts=total_quizzes,
        quiz_accuracy=quiz_accuracy,
        recall_completion_rate=recall_rate,
        mastery_snapshots=snapshots,
        average_mastery=avg_mastery,
        learning_velocity=velocity,
    )
