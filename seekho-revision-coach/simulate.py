from dotenv import load_dotenv

load_dotenv()

import json
import os
import sys
import time
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from app.database import init_db, seed_videos, get_connection
from app.services.content_processor import process_all_videos
from app.services.learner_model import (
    get_learner_profile,
    get_learning_velocity,
    initialize_mastery_for_video,
    update_mastery,
)
from app.services.quiz_engine import generate_quiz, evaluate_answer
from app.services.recap_generator import generate_recap
from app.services.recommender import recommend_next
from app.services.recall_scheduler import schedule_recall, get_due_recalls, complete_recall


def setup():
    print("=" * 60)
    print("SEEKHO REVISION COACH — SIMULATION")
    print("=" * 60)

    print("\n[1/3] Initializing database...")
    init_db()
    seed_videos()

    print("[2/3] Checking if videos need processing...")
    conn = get_connection()
    concepts_count = conn.execute("SELECT COUNT(*) as cnt FROM concepts").fetchone()["cnt"]
    conn.close()

    if concepts_count == 0:
        print("[2/3] Processing all video transcripts...")
        results = process_all_videos()
        for r in results:
            print(f"  Video {r['video_id']}: {r['concepts_extracted']} concepts extracted")
    else:
        print(f"[2/3] Videos already processed ({concepts_count} concepts in DB)")

    print("[3/3] Setup complete!\n")


def create_learner(name: str) -> int:
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute("INSERT INTO learners (name) VALUES (?)", (name,))
    learner_id = cursor.lastrowid
    conn.commit()
    conn.close()
    return learner_id


def simulate_watch(learner_id: int, video_id: int, completion_pct: float, timestamp: datetime):
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute(
        "INSERT INTO watch_history (learner_id, video_id, completion_pct, timestamp) VALUES (?, ?, ?, ?)",
        (learner_id, video_id, completion_pct, timestamp.isoformat()),
    )
    conn.commit()
    conn.close()
    initialize_mastery_for_video(learner_id, video_id)


def simulate_quiz_session(learner_id: int, video_id: int, answer_correctly_pct: float = 0.7):
    """Generate and answer quiz questions, simulating a learner's performance."""
    try:
        questions = generate_quiz(learner_id, video_id, num_questions=3)
    except ValueError:
        return []

    results = []
    for q in questions:
        import random
        is_correct = random.random() < answer_correctly_pct

        # Fetch the actual correct answer from DB so simulation answers realistically
        correct_answer = _get_correct_answer(q["quiz_attempt_id"])

        if is_correct and correct_answer:
            answer = correct_answer
        elif q.get("options"):
            # Pick a wrong option for MCQ
            answer = "X"
        else:
            answer = "I don't know"

        try:
            eval_result = evaluate_answer(learner_id, q["quiz_attempt_id"], answer)
            results.append(eval_result)
        except Exception as e:
            print(f"    Warning: Quiz evaluation error: {e}")

    return results


def _get_correct_answer(quiz_attempt_id: int) -> str:
    """Look up the stored correct answer for a quiz attempt."""
    conn = get_connection()
    row = conn.execute(
        "SELECT correct_answer FROM quiz_attempts WHERE id = ?", (quiz_attempt_id,)
    ).fetchone()
    conn.close()
    return row["correct_answer"] if row else ""


def simulate_recall_session(learner_id: int, answer_correctly_pct: float = 0.7, as_of: datetime = None):
    """Check and answer due recall questions."""
    recalls = get_due_recalls(learner_id, as_of=as_of)
    results = []

    for r in recalls:
        import random
        if random.random() < answer_correctly_pct:
            # Use the stored correct answer so the LLM evaluator can match it
            answer = r.get("correct_answer", "correct recall answer")
        else:
            answer = "I forgot"

        try:
            eval_result = complete_recall(learner_id, r["recall_id"], answer)
            results.append(eval_result)
        except Exception as e:
            print(f"    Warning: Recall evaluation error: {e}")

    return results


def simulate_learner_journey(name: str, profile: dict):
    print(f"\n{'─' * 50}")
    print(f"SIMULATING: {name}")
    print(f"Profile: watches={profile['watches_all']}, quizzes={profile['does_quizzes']}, "
          f"recall={profile['does_recall']}, accuracy={profile['accuracy']}")
    print(f"{'─' * 50}")

    learner_id = create_learner(name)

    conn = get_connection()
    all_videos = conn.execute("SELECT id, title FROM videos ORDER BY id").fetchall()
    conn.close()

    video_queue = list(all_videos)
    base_time = datetime.now(timezone.utc) - timedelta(days=5)

    daily_log = []

    for day in range(1, 6):
        day_time = base_time + timedelta(days=day - 1)
        day_summary = {"day": day, "videos_watched": [], "quiz_results": [], "recall_results": []}

        print(f"\n  Day {day}:")

        # Watch videos
        videos_today = min(profile["videos_per_day"], len(video_queue))
        for _ in range(videos_today):
            if not video_queue:
                break

            video = video_queue.pop(0)
            completion = 1.0 if profile["watches_all"] else 0.3
            simulate_watch(learner_id, video["id"], completion, day_time)
            day_summary["videos_watched"].append(video["title"])
            print(f"    Watched: {video['title']} ({completion*100:.0f}%)")

            # Generate recap (always happens after watching)
            try:
                recap = generate_recap(learner_id, video["id"])
                print(f"    Recap: {' | '.join(recap['bullets'][:2])}...")
            except Exception as e:
                print(f"    Recap error: {e}")

            # Quiz
            if profile["does_quizzes"]:
                quiz_results = simulate_quiz_session(
                    learner_id, video["id"], profile["accuracy"]
                )
                correct = sum(1 for r in quiz_results if r.get("correct"))
                total = len(quiz_results)
                day_summary["quiz_results"].extend(quiz_results)
                print(f"    Quiz: {correct}/{total} correct")

                # Schedule recall for quizzed concepts
                if profile["does_recall"]:
                    conn = get_connection()
                    concepts = conn.execute(
                        "SELECT id FROM concepts WHERE video_id = ?", (video["id"],)
                    ).fetchall()
                    conn.close()
                    for c in concepts:
                        schedule_recall(learner_id, c["id"], base_time=day_time)

            time.sleep(0.5)  # Rate limiting for API calls

        # Recall checks (from previous days)
        if profile["does_recall"] and day > 1:
            recall_results = simulate_recall_session(
                learner_id, profile["accuracy"], as_of=day_time + timedelta(hours=20)
            )
            day_summary["recall_results"] = recall_results
            if recall_results:
                correct = sum(1 for r in recall_results if r.get("correct"))
                print(f"    Recall: {correct}/{len(recall_results)} recalled correctly")

        daily_log.append(day_summary)

    # Get recommendation
    rec = recommend_next(learner_id)
    if rec:
        print(f"\n  Next recommended: {rec['title']} (score: {rec['score']})")

    return learner_id, daily_log


def generate_metrics_report(learner_ids: dict):
    print("\n" + "=" * 60)
    print("METRICS REPORT")
    print("=" * 60)

    metrics = {}
    for name, lid in learner_ids.items():
        profile = get_learner_profile(lid)
        velocity = get_learning_velocity(lid)

        conn = get_connection()
        cursor = conn.cursor()

        quiz_stats = cursor.execute(
            """SELECT COUNT(*) as total,
                      SUM(CASE WHEN correct = 1 THEN 1 ELSE 0 END) as correct,
                      AVG(CASE WHEN correct IS NOT NULL THEN CAST(correct AS FLOAT) END) as accuracy
               FROM quiz_attempts WHERE learner_id = ?""",
            (lid,),
        ).fetchone()

        recall_stats = cursor.execute(
            """SELECT COUNT(*) as total,
                      SUM(CASE WHEN completed = 1 THEN 1 ELSE 0 END) as completed,
                      SUM(CASE WHEN recall_correct = 1 THEN 1 ELSE 0 END) as correct
               FROM recall_schedule WHERE learner_id = ?""",
            (lid,),
        ).fetchone()

        videos_watched = cursor.execute(
            "SELECT COUNT(DISTINCT video_id) FROM watch_history WHERE learner_id = ?",
            (lid,),
        ).fetchone()[0]

        conn.close()

        effective_scores = [v["effective_score"] for v in profile.values()]
        avg_mastery = sum(effective_scores) / len(effective_scores) if effective_scores else 0

        raw_scores = [v["raw_score"] for v in profile.values()]
        avg_raw = sum(raw_scores) / len(raw_scores) if raw_scores else 0

        memory_strengths = [v["memory_strength"] for v in profile.values()]
        avg_memory = sum(memory_strengths) / len(memory_strengths) if memory_strengths else 0

        metrics[name] = {
            "learner_id": lid,
            "videos_watched": videos_watched,
            "total_concepts": len(profile),
            "avg_raw_mastery": round(avg_raw, 4),
            "avg_effective_mastery": round(avg_mastery, 4),
            "avg_memory_strength": round(avg_memory, 4),
            "learning_velocity": velocity,
            "quiz_total": quiz_stats["total"],
            "quiz_correct": quiz_stats["correct"] or 0,
            "quiz_accuracy": round(float(quiz_stats["accuracy"] or 0), 4),
            "recall_total": recall_stats["total"],
            "recall_completed": recall_stats["completed"] or 0,
            "recall_correct": recall_stats["correct"] or 0,
            "recall_completion_rate": round(
                (recall_stats["completed"] or 0) / recall_stats["total"], 4
            ) if recall_stats["total"] > 0 else 0,
        }

    # Print comparison table
    print(f"\n{'Metric':<30} ", end="")
    for name in metrics:
        print(f"{name:<20} ", end="")
    print()
    print("─" * (30 + 21 * len(metrics)))

    rows = [
        ("Videos Watched", "videos_watched"),
        ("Concepts Tracked", "total_concepts"),
        ("Raw Mastery (avg)", "avg_raw_mastery"),
        ("Effective Mastery (avg)", "avg_effective_mastery"),
        ("Memory Strength (avg)", "avg_memory_strength"),
        ("Learning Velocity", "learning_velocity"),
        ("Quiz Attempts", "quiz_total"),
        ("Quiz Accuracy", "quiz_accuracy"),
        ("Recall Scheduled", "recall_total"),
        ("Recall Completed", "recall_completed"),
        ("Recall Accuracy (of done)", "recall_correct"),
        ("Recall Completion Rate", "recall_completion_rate"),
    ]

    for label, key in rows:
        print(f"{label:<30} ", end="")
        for name in metrics:
            val = metrics[name][key]
            if isinstance(val, float):
                print(f"{val:<20.4f} ", end="")
            else:
                print(f"{val:<20} ", end="")
        print()

    # Print summary insights
    print(f"\n{'─' * 60}")
    print("KEY INSIGHTS:")
    print(f"{'─' * 60}")

    names = list(metrics.keys())
    if len(names) >= 3:
        best = max(names, key=lambda n: metrics[n]["avg_effective_mastery"])
        worst = min(names, key=lambda n: metrics[n]["avg_effective_mastery"])

        print(f"  Highest effective mastery: {best} ({metrics[best]['avg_effective_mastery']:.2%})")
        print(f"  Lowest effective mastery:  {worst} ({metrics[worst]['avg_effective_mastery']:.2%})")

        mastery_diff = metrics[best]["avg_effective_mastery"] - metrics[worst]["avg_effective_mastery"]
        print(f"  Mastery gap (best vs worst): {mastery_diff:.2%}")

        if metrics[best]["recall_completion_rate"] > metrics[worst]["recall_completion_rate"]:
            print(f"  Spaced repetition impact: Learners who complete recalls retain {mastery_diff:.0%} more knowledge")

    # Save as JSON
    output = {
        "simulation_timestamp": datetime.now(timezone.utc).isoformat(),
        "learner_metrics": metrics,
        "comparison": {
            "best_mastery_learner": max(names, key=lambda n: metrics[n]["avg_effective_mastery"]),
            "best_quiz_accuracy_learner": max(names, key=lambda n: metrics[n]["quiz_accuracy"]),
            "retention_gap": round(
                max(m["avg_effective_mastery"] for m in metrics.values())
                - min(m["avg_effective_mastery"] for m in metrics.values()),
                4,
            ),
        },
    }

    with open("simulation_results.json", "w") as f:
        json.dump(output, f, indent=2)

    print(f"\nFull results saved to simulation_results.json")
    return output


def main():
    import random
    random.seed(42)  # Reproducible results

    setup()

    # Define 3 learner profiles
    profiles = {
        "Aarav (Diligent)": {
            "watches_all": True,
            "does_quizzes": True,
            "does_recall": True,
            "accuracy": 0.75,
            "videos_per_day": 1,
        },
        "Priya (Casual)": {
            "watches_all": True,
            "does_quizzes": False,
            "does_recall": False,
            "accuracy": 0.5,
            "videos_per_day": 2,
        },
        "Rahul (Moderate)": {
            "watches_all": True,
            "does_quizzes": True,
            "does_recall": False,
            "accuracy": 0.6,
            "videos_per_day": 1,
        },
    }

    learner_ids = {}
    for name, profile in profiles.items():
        lid, _ = simulate_learner_journey(name, profile)
        learner_ids[name] = lid

    # Generate metrics comparison
    generate_metrics_report(learner_ids)


if __name__ == "__main__":
    main()
