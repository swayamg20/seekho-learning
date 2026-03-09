from pydantic import BaseModel
from typing import Optional


class VideoIn(BaseModel):
    title: str
    topic: str
    difficulty: str
    transcript: str


class LearnerCreate(BaseModel):
    name: str


class LearnerOut(BaseModel):
    id: int
    name: str


class SessionStartRequest(BaseModel):
    learner_id: int
    video_id: int
    completion_pct: float = 1.0


class RecapOut(BaseModel):
    bullets: list[str]
    targeted_concepts: list[dict]


class QuizQuestion(BaseModel):
    quiz_attempt_id: int
    concept_id: int
    concept_name: str
    question: str
    options: Optional[list[str]] = None
    difficulty_level: int


class QuizAnswerRequest(BaseModel):
    quiz_attempt_id: int
    learner_answer: str


class QuizEvaluation(BaseModel):
    correct: bool
    explanation: str
    updated_mastery: float
    concept_name: str


class RecommendationOut(BaseModel):
    video_id: int
    title: str
    topic: str
    score: float
    score_breakdown: dict
    reason: str


class RecallQuestion(BaseModel):
    recall_id: int
    concept_name: str
    question: str
    correct_answer: Optional[str] = None


class RecallAnswerRequest(BaseModel):
    recall_id: int
    learner_answer: str


class RecallEvaluation(BaseModel):
    correct: bool
    explanation: str
    updated_mastery: float
    next_recall_hours: float


class MasterySnapshot(BaseModel):
    concept_id: int
    concept_name: str
    raw_score: float
    effective_score: float
    memory_strength: float
    decay_rate: float
    hours_since_tested: Optional[float] = None


class LearnerMetrics(BaseModel):
    learner_id: int
    learner_name: str
    total_videos_watched: int
    total_quiz_attempts: int
    quiz_accuracy: float
    recall_completion_rate: float
    mastery_snapshots: list[MasterySnapshot]
    average_mastery: float
    learning_velocity: float


class ComparisonMetrics(BaseModel):
    learners: list[LearnerMetrics]
    summary: dict
