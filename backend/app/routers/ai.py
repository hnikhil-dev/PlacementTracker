import json
import uuid
import datetime
import logging
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from app.database import get_db, to_utc_naive
from app.auth import get_current_user, require_student
from app.services.ai_service import generate_quiz, get_feedback, get_skill_gap_plan
from app.services.rate_limit import rate_limit_quiz

logger = logging.getLogger("placement-tracker.routers.ai")
router = APIRouter(prefix="/api/ai", tags=["ai"])

QUIZ_COOLDOWN_HOURS = 24
QUIZ_SESSION_MINUTES = 15


class QuizRequest(BaseModel):
    skill: str


class FeedbackRequest(BaseModel):
    skill: str
    score: int
    total: int | None = 5


class SkillGapRequest(BaseModel):
    targetRole: str | None = "Software Engineer"
    requiredSkills: list[str]


@router.post("/quiz", dependencies=[Depends(rate_limit_quiz)])
def api_generate_quiz(req: QuizRequest, current_user: dict = Depends(require_student)):
    skill_clean = (req.skill or "").strip()
    if not skill_clean:
        raise HTTPException(status_code=400, detail="Skill parameter is required.")

    now = datetime.datetime.now(datetime.timezone.utc)
    cooldown_cutoff = to_utc_naive(now - datetime.timedelta(hours=QUIZ_COOLDOWN_HOURS))

    with get_db() as cur:
        # Enforce 24-hour failed-attempt cooldown on the backend
        cur.execute("""
            SELECT attempted_at
            FROM quiz_attempts
            WHERE user_id = %s
              AND LOWER(skill_name) = LOWER(%s)
              AND passed = FALSE
              AND attempted_at > %s
            ORDER BY attempted_at DESC
            LIMIT 1;
        """, (current_user["id"], skill_clean, cooldown_cutoff))
        recent_fail = cur.fetchone()
        if recent_fail:
            failed_at = recent_fail["attempted_at"]
            if failed_at.tzinfo is None:
                failed_at = failed_at.replace(tzinfo=datetime.timezone.utc)
            rem_seconds = max(60, int((failed_at + datetime.timedelta(hours=QUIZ_COOLDOWN_HOURS) - now).total_seconds()))
            hours_left = (rem_seconds + 3599) // 3600
            raise HTTPException(
                status_code=429,
                detail=f"You failed the {skill_clean} quiz recently. Please wait ~{hours_left} hour(s) before retrying."
            )

        quiz_data = generate_quiz(skill_clean)
        session_id = str(uuid.uuid4())
        expires_at = now + datetime.timedelta(minutes=QUIZ_SESSION_MINUTES)

        cur.execute("""
            INSERT INTO quiz_sessions (id, user_id, skill_name, questions, created_at, expires_at, submitted)
            VALUES (%s, %s, %s, %s, %s, %s, FALSE);
        """, (session_id, current_user["id"], skill_clean, json.dumps(quiz_data), to_utc_naive(now), to_utc_naive(expires_at)))

    # Strip correctIndex before sending to client (anti-cheat)
    sanitized_questions = [
        {"question": q.get("question", ""), "options": q.get("options", [])}
        for q in quiz_data
    ]
    return {
        "success": True,
        "session_id": session_id,
        "skill": skill_clean,
        "expires_at": expires_at.isoformat(),
        "quiz": sanitized_questions,
    }


@router.post("/feedback")
def api_get_feedback(req: FeedbackRequest, current_user: dict = Depends(get_current_user)):
    if not req.skill:
        raise HTTPException(status_code=400, detail="Skill and score parameters are required.")

    fb = get_feedback(req.skill.strip(), req.score, req.total or 5)
    return {"feedback": fb}


@router.post("/skill-gap")
def api_get_skill_gap(
    req: SkillGapRequest,
    current_user: dict = Depends(get_current_user)
):
    if not req.requiredSkills:
        raise HTTPException(status_code=400, detail="Required skills list is required.")

    combined_skills = list(dict.fromkeys((current_user.get("verified_skills") or []) + (current_user.get("skills") or [])))
    plan = get_skill_gap_plan(combined_skills, req.targetRole or "Software Engineer", req.requiredSkills)
    return plan
