import json
from app.database import get_connection
from app.services.learner_model import get_learner_profile


def recommend_next(learner_id: int) -> dict | None:
    conn = get_connection()
    cursor = conn.cursor()

    # Get videos the learner hasn't watched or watched < 50%
    watched = cursor.execute(
        """SELECT video_id, MAX(completion_pct) as max_completion
           FROM watch_history WHERE learner_id = ?
           GROUP BY video_id""",
        (learner_id,),
    ).fetchall()

    watched_map = {w["video_id"]: w["max_completion"] for w in watched}

    all_videos = cursor.execute(
        "SELECT id, title, topic, difficulty FROM videos"
    ).fetchall()

    profile = get_learner_profile(learner_id)

    candidates = []
    for video in all_videos:
        if watched_map.get(video["id"], 0) >= 0.5:
            continue  # Already watched enough

        # Get concepts for this video
        concepts = cursor.execute(
            "SELECT id, name, prerequisites FROM concepts WHERE video_id = ?",
            (video["id"],),
        ).fetchall()

        if not concepts:
            continue

        # Calculate concept gap
        mastery_scores = []
        for c in concepts:
            m = profile.get(c["id"], {}).get("effective_score", 0.0)
            mastery_scores.append(1.0 - m)
        concept_gap = sum(mastery_scores) / len(mastery_scores) if mastery_scores else 1.0

        # Check prerequisite readiness
        all_prereq_concepts = set()
        for c in concepts:
            prereqs = json.loads(c["prerequisites"]) if c["prerequisites"] else []
            # Find concept IDs that match prerequisite names
            for prereq_name in prereqs:
                prereq_row = cursor.execute(
                    "SELECT id FROM concepts WHERE name = ?", (prereq_name,)
                ).fetchone()
                if prereq_row:
                    all_prereq_concepts.add(prereq_row["id"])

        if all_prereq_concepts:
            ready_count = sum(
                1 for pid in all_prereq_concepts
                if profile.get(pid, {}).get("effective_score", 0.0) > 0.5
            )
            prereq_ready = ready_count / len(all_prereq_concepts)
        else:
            prereq_ready = 1.0  # No prerequisites needed

        # Filter out videos where prerequisites aren't met
        if prereq_ready < 0.8:
            continue

        # Forgetting urgency — max decay urgency among related concepts already seen
        forgetting_urgency = 0.0
        for c in concepts:
            m = profile.get(c["id"])
            if m and m["raw_score"] > 0:
                decay_gap = m["raw_score"] - m["effective_score"]
                forgetting_urgency = max(forgetting_urgency, decay_gap)

        # Final score
        final_score = concept_gap * 0.5 + prereq_ready * 0.3 + forgetting_urgency * 0.2

        candidates.append({
            "video_id": video["id"],
            "title": video["title"],
            "topic": video["topic"],
            "score": round(final_score, 4),
            "score_breakdown": {
                "concept_gap": round(concept_gap, 4),
                "prereq_ready": round(prereq_ready, 4),
                "forgetting_urgency": round(forgetting_urgency, 4),
            },
        })

    conn.close()

    if not candidates:
        return None

    # Sort by score descending
    candidates.sort(key=lambda x: x["score"], reverse=True)
    best = candidates[0]

    reasons = []
    if best["score_breakdown"]["concept_gap"] > 0.5:
        reasons.append("lots of new concepts to learn")
    if best["score_breakdown"]["forgetting_urgency"] > 0.1:
        reasons.append("reinforces concepts you're starting to forget")
    if best["score_breakdown"]["prereq_ready"] == 1.0:
        reasons.append("you have all the prerequisites mastered")
    if not reasons:
        reasons.append("best fit for your current learning level")

    best["reason"] = "; ".join(reasons)
    return best
