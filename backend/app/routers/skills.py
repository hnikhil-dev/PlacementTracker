import uuid
import datetime
import logging
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from app.database import get_db, parse_skills, parse_json_col, to_json, to_utc_naive
from app.auth import get_current_user, require_student
from app.routers.internships import calculate_match_ratio

logger = logging.getLogger("placement-tracker.routers.skills")
router = APIRouter(prefix="/api/skills", tags=["skills"])


class SubmitQuizRequest(BaseModel):
    session_id: str
    answers: list[int]


def grade_quiz_answers(questions: list[dict], answers: list[int]) -> tuple[int, int, bool]:
    """Pure server-side quiz grader. Passing threshold: >= 4 out of 5 (or >= 80%)."""
    total = len(questions)
    if total == 0:
        return 0, 0, False
    score = 0
    for idx, q in enumerate(questions):
        selected = answers[idx] if idx < len(answers) else -1
        if selected == q.get("correctIndex"):
            score += 1
    passed = score >= min(4, total) if total == 5 else (score / total) >= 0.8
    return score, total, passed


@router.get("/catalog")
def get_skills_catalog(current_user: dict = Depends(get_current_user)):
    with get_db() as cur:
        cur.execute("SELECT name FROM skills ORDER BY name ASC;")
        rows = cur.fetchall()
    return {"status": "success", "data": [r["name"] for r in rows]}


@router.post("/submit")
def submit_quiz(
    req: SubmitQuizRequest,
    current_user: dict = Depends(require_student),
):
    try:
        sess_uuid = str(uuid.UUID(req.session_id))
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid quiz session_id.")

    now = datetime.datetime.now(datetime.timezone.utc)

    with get_db() as cur:
        cur.execute("""
            SELECT id, user_id, skill_name, questions, expires_at, submitted
            FROM quiz_sessions
            WHERE id = %s AND user_id = %s
            FOR UPDATE;
        """, (sess_uuid, current_user["id"]))
        sess = cur.fetchone()
        if not sess:
            raise HTTPException(status_code=404, detail="Quiz session not found.")
        if sess["submitted"]:
            raise HTTPException(status_code=400, detail="This quiz session has already been submitted.")

        expires_at = sess["expires_at"]
        if expires_at.tzinfo is None:
            expires_at = expires_at.replace(tzinfo=datetime.timezone.utc)
        if now > expires_at:
            raise HTTPException(status_code=400, detail="Quiz session has expired.")

        questions = parse_json_col(sess["questions"], [])
        if not isinstance(questions, list):
            questions = []
        score, total, passed = grade_quiz_answers(questions, req.answers)
        clean_skill = sess["skill_name"].strip()

        cur.execute("UPDATE quiz_sessions SET submitted = TRUE WHERE id = %s;", (sess_uuid,))
        cur.execute("""
            INSERT INTO quiz_attempts (id, user_id, skill_name, score, passed, attempted_at)
            VALUES (%s, %s, %s, %s, %s, %s);
        """, (str(uuid.uuid4()), str(current_user["id"]), clean_skill, score, passed, to_utc_naive(now)))

    if not passed:
        return {
            "passed": False,
            "score": score,
            "total": total,
            "skill": clean_skill,
            "message": f"You scored {score}/{total}. You need 4/5 to pass. Wait 24h before retrying.",
        }

    verified = list(current_user.get("verified_skills") or [])
    all_skills = list(current_user.get("skills") or [])
    if not any(v.lower() == clean_skill.lower() for v in verified):
        verified.append(clean_skill)
    if not any(s.lower() == clean_skill.lower() for s in all_skills):
        all_skills.append(clean_skill)

    with get_db() as cur:
        cur.execute("""
            UPDATE users
            SET verified_skills = %s, skills = %s
            WHERE id = %s;
        """, (to_json(verified), to_json(all_skills), str(current_user["id"])))

        cur.execute("""
            SELECT id, company_name, role_title, required_skills
            FROM internships
            WHERE COALESCE(is_active, TRUE) = TRUE;
        """)
        all_jobs = cur.fetchall()

    matches = []
    for job in all_jobs:
        req_skills = parse_skills(job.get("required_skills"))
        m_info = calculate_match_ratio(verified, req_skills)
        matches.append({
            "id": str(job["id"]),
            "company_name": job.get("company_name"),
            "role_title": job.get("role_title"),
            "matchPercentage": m_info["matchPercentage"],
            "matchedSkills": m_info["matchedSkills"],
            "missingSkills": m_info["missingSkills"],
            "isPerfect": m_info["isPerfectMatch"],
            "isGood": m_info["isGoodMatch"]
        })

    matches.sort(key=lambda x: x["matchPercentage"], reverse=True)
    top_matches = [
        {
            "id": m["id"],
            "company_name": m["company_name"],
            "role_title": m["role_title"],
            "matchPercentage": m["matchPercentage"],
            "matchedSkills": m["matchedSkills"],
            "missingSkills": m["missingSkills"]
        }
        for m in matches if m["matchPercentage"] > 0
    ][:5]

    return {
        "passed": True,
        "score": score,
        "total": total,
        "skill": clean_skill,
        "message": "Skill Verified Successfully!",
        "verifiedSkill": clean_skill,
        "totalVerifiedSkills": len(verified),
        "topMatches": top_matches,
        "matchInfo": {
            "totalJobsAnalyzed": len(matches),
            "perfectMatches": sum(1 for m in matches if m["isPerfect"]),
            "goodMatches": sum(1 for m in matches if m["isGood"]),
        }
    }


@router.get("/history")
def get_quiz_history(current_user: dict = Depends(get_current_user)):
    with get_db() as cur:
        cur.execute("""
            SELECT id, skill_name, score, passed, attempted_at
            FROM quiz_attempts
            WHERE user_id = %s
            ORDER BY attempted_at DESC
            LIMIT 20;
        """, (str(current_user["id"]),))
        attempts = cur.fetchall()

    formatted = []
    for a in attempts:
        t_str = a["attempted_at"].isoformat() if a.get("attempted_at") else None
        formatted.append({
            "id": str(a["id"]),
            "skill_name": a.get("skill_name"),
            "score": a.get("score"),
            "passed": a.get("passed"),
            "created_at": t_str,
            "attempted_at": t_str
        })

    return {"status": "success", "data": formatted}
