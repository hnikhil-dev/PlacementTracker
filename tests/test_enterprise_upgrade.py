"""
Comprehensive unit tests for the Enterprise Placement Tracker upgrade:
- Two-layer Student Drive Eligibility Engine (Hard Gates vs Soft Drive Criteria)
- Mock Interview Remediation & Post-Training Interview Test unlock
- DSE vs Regular conditional academic marks validation
- Auto-identified training needs
- Server-side quiz grading
- Expectation match scoring
"""

import sys
import unittest
from pathlib import Path

backend_dir = Path(__file__).resolve().parent.parent / "backend"
if str(backend_dir) not in sys.path:
    sys.path.insert(0, str(backend_dir))

from fastapi import HTTPException  # noqa: E402
from app.services.eligibility_service import (  # noqa: E402
    compute_auto_training_needs,
    evaluate_student_drive_eligibility,
    validate_academic_marks_payload,
)
from app.routers.internships import calculate_expectation_match, calculate_match_ratio  # noqa: E402
from app.routers.skills import grade_quiz_answers  # noqa: E402
from app.services.pdf_service import generate_ats_resume_pdf  # noqa: E402
from app.services.rate_limit import SlidingWindowRateLimiter  # noqa: E402
from app.services.ai_service import get_emergency_quiz  # noqa: E402
from app.auth import create_access_token, decode_token  # noqa: E402


def _base_policy(**overrides):
    p = {
        "min_aggregate_pct": 60.0,
        "max_active_atkt": 0,
        "max_offers_per_student": 2,
        "allow_higher_studies": False,
        "allow_startup": False,
        "require_mock_interview_pass": True,
        "min_mock_interview_pct": 60.0,
        "require_language_test_pass": True,
        "min_language_test_pct": 60.0,
        "require_aptitude_pass": True,
        "min_aptitude_avg_pct": 60.0,
        "waive_unscheduled_training_gate": True,
    }
    p.update(overrides)
    return p


def _base_student(**overrides):
    s = {
        "branch_code": "COMP",
        "branch_name": "Computer Engineering",
        "study_year": 4,
        "is_dse": False,
        "batch_year": 2027,
        "tenth_pct": 85.0,
        "twelfth_pct": 80.0,
        "diploma_pct": None,
        "aggregate_pct": 74.0,
        "cgpa": 8.2,
        "active_atkt_count": 0,
        "verification_status": "Verified",
        "marks_locked": True,
        "consent_signed": True,
        "career_preference": "Placement",
        "is_already_employed": False,
        "is_graduated": False,
        "english_gradation": "Good",
        "expected_companies": ["Google", "Microsoft"],
        "expected_locations": ["Pune", "Bengaluru"],
        "expected_package_lpa": 8.0,
    }
    s.update(overrides)
    return s


def _base_assessments(**overrides):
    a = {
        "mock_pct": 75.0,
        "mock_passed": True,
        "mock_count": 1,
        "post_training_pct": None,
        "post_training_passed": False,
        "post_training_after_completion": False,
        "post_training_qualifying_pct": 60.0,
        "best_interview_pct": 75.0,
        "language_pct": 72.0,
        "language_count": 1,
        "aptitude_avg": 68.0,
        "aptitude_count": 2,
        "grooming_completed": False,
        "any_grooming_session_scheduled": True,
        "low_grooming_subscore": False,
    }
    a.update(overrides)
    return a


def _base_drive(**overrides):
    d = {
        "company_name": "Google",
        "location": "Bengaluru",
        "mode": "Hybrid",
        "package_lpa": 12.0,
        "min_tenth_pct": 60.0,
        "min_twelfth_or_diploma_pct": 60.0,
        "min_aggregate_pct": 60.0,
        "max_active_atkt": 0,
        "allowed_branches": ["COMP", "CS(IoT)"],
        "allowed_study_years": [4],
        "allow_dse": True,
        "allowed_batch_years": [2027],
        "allow_higher_studies_override": None,
        "allow_startup_override": None,
    }
    d.update(overrides)
    return d


class TestEligibilityEngine(unittest.TestCase):
    def test_fully_eligible_student(self):
        res = evaluate_student_drive_eligibility(
            _base_student(), _base_policy(), _base_drive(), _base_assessments(), offers_count=0
        )
        self.assertTrue(res["eligible"])
        self.assertEqual(res["reasons"], [])

    def test_hard_gates_block_even_with_admin_override(self):
        # Unverified marks
        res1 = evaluate_student_drive_eligibility(
            _base_student(verification_status="Pending", marks_locked=False),
            _base_policy(), _base_drive(), _base_assessments(), offers_count=0, override=True
        )
        self.assertFalse(res1["eligible"])
        self.assertTrue(res1["hard_blocked"])

        # Unsigned consent
        res2 = evaluate_student_drive_eligibility(
            _base_student(consent_signed=False),
            _base_policy(), _base_drive(), _base_assessments(), offers_count=0, override=True
        )
        self.assertFalse(res2["eligible"])

        # Already employed
        res3 = evaluate_student_drive_eligibility(
            _base_student(is_already_employed=True, career_preference="Already Employed"),
            _base_policy(), _base_drive(), _base_assessments(), offers_count=0, override=True
        )
        self.assertFalse(res3["eligible"])

        # 2-offer cap reached
        res4 = evaluate_student_drive_eligibility(
            _base_student(),
            _base_policy(max_offers_per_student=2), _base_drive(), _base_assessments(), offers_count=2, override=True
        )
        self.assertFalse(res4["eligible"])

    def test_admin_override_bypasses_layer2_soft_criteria(self):
        student = _base_student(aggregate_pct=55.0, active_atkt_count=1, branch_code="MECH")
        res_no = evaluate_student_drive_eligibility(
            student, _base_policy(), _base_drive(), _base_assessments(), offers_count=0, override=False
        )
        self.assertFalse(res_no["eligible"])
        self.assertFalse(res_no["hard_blocked"])

        res_yes = evaluate_student_drive_eligibility(
            student, _base_policy(), _base_drive(), _base_assessments(), offers_count=0, override=True
        )
        self.assertTrue(res_yes["eligible"])
        self.assertTrue(res_yes["override_applied"])

    def test_missing_aptitude_test_fails_as_zero(self):
        res = evaluate_student_drive_eligibility(
            _base_student(), _base_policy(), _base_drive(),
            _base_assessments(aptitude_count=0, aptitude_avg=0.0), offers_count=0
        )
        self.assertFalse(res["eligible"])
        self.assertTrue(any("Aptitude" in r for r in res["reasons"]))

    def test_higher_studies_and_startup_overrides(self):
        hs_student = _base_student(career_preference="Higher Studies")
        # Global FALSE + drive None -> blocked
        res1 = evaluate_student_drive_eligibility(
            hs_student, _base_policy(allow_higher_studies=False), _base_drive(allow_higher_studies_override=None),
            _base_assessments(), offers_count=0
        )
        self.assertFalse(res1["eligible"])

        # Global FALSE + drive TRUE -> allowed
        res2 = evaluate_student_drive_eligibility(
            hs_student, _base_policy(allow_higher_studies=False), _base_drive(allow_higher_studies_override=True),
            _base_assessments(), offers_count=0
        )
        self.assertTrue(res2["eligible"])

    def test_dse_vs_regular_cutoffs(self):
        dse_student = _base_student(is_dse=True, twelfth_pct=None, diploma_pct=78.0)
        res_ok = evaluate_student_drive_eligibility(
            dse_student, _base_policy(), _base_drive(min_twelfth_or_diploma_pct=75.0, allow_dse=True),
            _base_assessments(), offers_count=0
        )
        self.assertTrue(res_ok["eligible"])

        res_no_dse = evaluate_student_drive_eligibility(
            dse_student, _base_policy(), _base_drive(allow_dse=False),
            _base_assessments(), offers_count=0
        )
        self.assertFalse(res_no_dse["eligible"])


class TestMockInterviewRemediation(unittest.TestCase):
    def test_failed_mock_blocked_until_training_and_retest_pass(self):
        # Failed mock, no training yet
        res_blocked = evaluate_student_drive_eligibility(
            _base_student(), _base_policy(), _base_drive(),
            _base_assessments(mock_pct=45.0, mock_passed=False, grooming_completed=False, post_training_after_completion=False),
            offers_count=0
        )
        self.assertFalse(res_blocked["eligible"])

        # Completed training + passed Post-Training Interview Test at exact 60.0% (>= qualifying_pct)
        res_unlocked = evaluate_student_drive_eligibility(
            _base_student(), _base_policy(), _base_drive(),
            _base_assessments(
                mock_pct=45.0, mock_passed=False,
                grooming_completed=True, post_training_pct=60.0,
                post_training_passed=True, post_training_after_completion=True
            ),
            offers_count=0
        )
        self.assertTrue(res_unlocked["eligible"])


class TestDseMarksValidationAndTrainingNeeds(unittest.TestCase):
    def test_dse_clears_twelfth_and_requires_diploma_on_submit(self):
        tw, dip = validate_academic_marks_payload(
            is_dse=True, tenth_pct=85.0, twelfth_pct=70.0, diploma_pct=82.0,
            aggregate_pct=75.0, cgpa=8.0, active_atkt_count=0, require_complete=True
        )
        self.assertIsNone(tw)
        self.assertEqual(dip, 82.0)

        with self.assertRaises(HTTPException):
            validate_academic_marks_payload(
                is_dse=True, tenth_pct=85.0, twelfth_pct=None, diploma_pct=None,
                aggregate_pct=75.0, cgpa=8.0, active_atkt_count=0, require_complete=True
            )

    def test_auto_training_needs_detection(self):
        needs = compute_auto_training_needs(
            _base_student(english_gradation="Poor"),
            _base_policy(),
            _base_assessments(mock_pct=40.0, aptitude_avg=45.0, aptitude_count=2, low_grooming_subscore=True),
            verified_skills=["Python"],
            drive_required_skills=["Python", "Docker"],
        )
        cats = {n["category"] for n in needs}
        self.assertEqual(cats, {"English & Soft-Skills", "Interview & Grooming", "Aptitude", "Technical"})


class TestQuizGradingAndExpectations(unittest.TestCase):
    def test_server_side_quiz_grading(self):
        qs = [
            {"correctIndex": 0},
            {"correctIndex": 1},
            {"correctIndex": 2},
            {"correctIndex": 3},
            {"correctIndex": 0},
        ]
        s_pass, tot, p_pass = grade_quiz_answers(qs, [0, 1, 2, 3, 1])
        self.assertEqual((s_pass, tot, p_pass), (4, 5, True))

        s_fail, _, p_fail = grade_quiz_answers(qs, [0, 1, 2, 0, 1])
        self.assertEqual((s_fail, p_fail), (3, False))

    def test_expectation_match(self):
        exp = calculate_expectation_match(_base_student(), _base_drive())
        self.assertEqual(exp["score"], 100)
        self.assertTrue(exp["companyMatch"])
        self.assertTrue(exp["locationMatch"])
        self.assertTrue(exp["packageMatch"])

    def test_server_pdf_generation(self):
        pdf = generate_ats_resume_pdf({
            "user_id": "u1",
            "full_name": "Aarav Sharma",
            "email": "aarav@college.edu",
            "academic_year": "2026-27",
            "verified_skills": ["Python", "SQL"],
            "self_reported_skills": ["Python", "SQL", "Docker"],
            "academics": {"branch_name": "Computer Engineering", "study_year": 4, "tenth_pct": 88, "twelfth_pct": 84, "aggregate_pct": 76, "cgpa": 8.4, "active_atkt_count": 0, "verification_status": "Verified"},
            "resume": {"headline": "Backend Engineer", "projects": [{"title": "Placement Tracker", "tech_stack": "FastAPI", "description": "Built campus system."}]},
        })
        self.assertTrue(pdf.startswith(b"%PDF-"))


class TestProductionHardening(unittest.TestCase):
    def test_rate_limiter_blocks_after_threshold(self):
        limiter = SlidingWindowRateLimiter(3, 60, "test")
        limiter.check("127.0.0.1")
        limiter.check("127.0.0.1")
        limiter.check("127.0.0.1")
        with self.assertRaises(HTTPException) as ctx:
            limiter.check("127.0.0.1")
        self.assertEqual(ctx.exception.status_code, 429)

    def test_token_version_claim_present_in_jwt(self):
        tok = create_access_token("u-123", "s@college.edu", "student", token_version=4)
        decoded = decode_token(tok)
        self.assertEqual(decoded.get("tv"), 4)

    def test_expanded_offline_quiz_banks(self):
        for skill in ("Data Structures", "AWS", "Linux", "Git", "C++", "Machine Learning", "REST API"):
            qs = get_emergency_quiz(skill)
            self.assertEqual(len(qs), 5, f"Expected 5 questions for {skill}")
            for q in qs:
                self.assertEqual(len(q["options"]), 4)
                self.assertIn(q["correctIndex"], (0, 1, 2, 3))


if __name__ == "__main__":
    unittest.main()
