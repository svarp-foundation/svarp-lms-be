from sqlalchemy import func, or_
from sqlalchemy.orm import Session
from . import models, schemas
from .certificate_generator import generate_certificate_code
from fastapi import HTTPException
from typing import Dict, List, Optional, Set


def calculate_dynamic_progress(db: Session, user_id: str, course_id: int) -> int:
    """Calculates completion progress on the fly in minimal queries."""
    # Check if certificate exists (if valid cert exists, progress is 100)
    cert = db.query(models.Certificate.id).filter(
        models.Certificate.user_id == str(user_id),
        models.Certificate.course_id == course_id,
        models.Certificate.revoked_at == None
    ).first()
    if cert:
        return 100

    total_lessons = (
        db.query(func.count(models.Lesson.id))
        .join(models.Module, models.Module.id == models.Lesson.module_id)
        .filter(models.Module.course_id == course_id)
        .scalar()
        or 0
    )

    if total_lessons == 0:
        return 0

    completed_ids: Set[int] = set(
        x[0] for x in (
            db.query(models.LessonCompletion.lesson_id)
            .join(models.Lesson, models.Lesson.id == models.LessonCompletion.lesson_id)
            .join(models.Module, models.Module.id == models.Lesson.module_id)
            .filter(
                models.LessonCompletion.user_id == str(user_id),
                models.Module.course_id == course_id
            )
            .all()
        )
    )

    submitted_ids: Set[int] = set(
        x[0] for x in (
            db.query(models.Assignment.lesson_id)
            .join(models.Submission, models.Submission.assignment_id == models.Assignment.id)
            .join(models.Lesson, models.Lesson.id == models.Assignment.lesson_id)
            .join(models.Module, models.Module.id == models.Lesson.module_id)
            .filter(
                models.Submission.user_id == str(user_id),
                models.Module.course_id == course_id,
                models.Submission.status.in_([
                    models.SubmissionStatus.SUBMITTED,
                    models.SubmissionStatus.UNDER_REVIEW,
                    models.SubmissionStatus.APPROVED,
                ]),
                models.Assignment.lesson_id != None
            )
            .all()
        )
    )

    done_count = len(completed_ids | submitted_ids)
    return min(100, int((done_count / total_lessons) * 100))


def calculate_dynamic_progress_batch(db: Session, user_id: str, course_ids: List[int]) -> Dict[int, int]:
    """Calculates completion progress for multiple courses simultaneously in bulk queries."""
    if not course_ids:
        return {}

    # Check existing valid certificates
    cert_courses = set(
        c[0] for c in db.query(models.Certificate.course_id).filter(
            models.Certificate.user_id == str(user_id),
            models.Certificate.course_id.in_(course_ids),
            models.Certificate.revoked_at == None
        ).all()
    )

    # 1. Total lessons per course
    total_counts = dict(
        db.query(models.Module.course_id, func.count(models.Lesson.id))
        .join(models.Lesson, models.Lesson.module_id == models.Module.id)
        .filter(models.Module.course_id.in_(course_ids))
        .group_by(models.Module.course_id)
        .all()
    )

    # 2. Completed lessons per course
    completed_rows = (
        db.query(models.Module.course_id, models.LessonCompletion.lesson_id)
        .join(models.Lesson, models.Lesson.id == models.LessonCompletion.lesson_id)
        .join(models.Module, models.Module.id == models.Lesson.module_id)
        .filter(
            models.LessonCompletion.user_id == str(user_id),
            models.Module.course_id.in_(course_ids)
        )
        .all()
    )

    # 3. Submitted assignment lessons per course (submitted, under review, or approved)
    submitted_rows = (
        db.query(models.Module.course_id, models.Assignment.lesson_id)
        .join(models.Submission, models.Submission.assignment_id == models.Assignment.id)
        .join(models.Lesson, models.Lesson.id == models.Assignment.lesson_id)
        .join(models.Module, models.Module.id == models.Lesson.module_id)
        .filter(
            models.Submission.user_id == str(user_id),
            models.Module.course_id.in_(course_ids),
            models.Submission.status.in_([
                models.SubmissionStatus.SUBMITTED,
                models.SubmissionStatus.UNDER_REVIEW,
                models.SubmissionStatus.APPROVED,
            ]),
            models.Assignment.lesson_id != None
        )
        .all()
    )

    done_per_course: Dict[int, Set[int]] = {cid: set() for cid in course_ids}
    for cid, lid in completed_rows:
        done_per_course[cid].add(lid)
    for cid, lid in submitted_rows:
        done_per_course[cid].add(lid)

    result: Dict[int, int] = {}
    for cid in course_ids:
        if cid in cert_courses:
            result[cid] = 100
        else:
            tot = total_counts.get(cid, 0)
            done = len(done_per_course.get(cid, set()))
            result[cid] = min(100, int((done / tot) * 100)) if tot > 0 else 0

    return result

def _get_course_assignments(db: Session, course_id: int) -> List[models.Assignment]:
    """Return all assignments belonging to a course (direct or via module/lesson)."""
    return (
        db.query(models.Assignment)
        .outerjoin(models.Lesson, models.Lesson.id == models.Assignment.lesson_id)
        .outerjoin(models.Module, models.Module.id == models.Lesson.module_id)
        .filter(
            or_(
                models.Assignment.course_id == course_id,
                models.Module.course_id == course_id,
            )
        )
        .all()
    )


def has_paid_certificate(db: Session, user_id: str, course_id: int) -> bool:
    """Return True if the user has a successful certificate payment for this course."""
    return bool(
        db.query(models.CoursePayment.id)
        .filter(
            models.CoursePayment.user_id == str(user_id),
            models.CoursePayment.course_id == course_id,
            models.CoursePayment.status == "success",
            models.CoursePayment.payment_type == "certificate",
        )
        .first()
    )


def get_curriculum_block_reason(
    db: Session,
    user_id: str,
    course: models.Course,
) -> Optional[str]:
    """Return a human-readable reason if curriculum/assignment rules block certification."""
    uid = str(user_id)

    if course.require_all_lessons_completed:
        progress = calculate_dynamic_progress(db, uid, course.id)
        if progress < 100:
            return "Course curriculum must be 100% completed to claim your certificate."

    if course.require_assignment_approval:
        assignments = _get_course_assignments(db, course.id)
        for assignment in assignments:
            approved = (
                db.query(models.Submission.id)
                .filter(
                    models.Submission.assignment_id == assignment.id,
                    models.Submission.user_id == uid,
                    models.Submission.status == models.SubmissionStatus.APPROVED,
                )
                .first()
            )
            if not approved:
                pending = (
                    db.query(models.Submission.id)
                    .filter(
                        models.Submission.assignment_id == assignment.id,
                        models.Submission.user_id == uid,
                        models.Submission.status.in_([
                            models.SubmissionStatus.SUBMITTED,
                            models.SubmissionStatus.UNDER_REVIEW,
                        ]),
                    )
                    .first()
                )
                if pending:
                    return "All assignments must be evaluated and approved by the instructor before certification."
                return "All course assignments must be submitted and approved before certification."

    if course.require_final_assignment:
        db_final = db.query(models.Assignment).filter(
            models.Assignment.course_id == course.id,
            models.Assignment.lesson_id == None,
        ).first()
        if db_final:
            allowed_statuses = (
                [models.SubmissionStatus.APPROVED]
                if course.require_assignment_approval
                else [
                    models.SubmissionStatus.APPROVED,
                    models.SubmissionStatus.SUBMITTED,
                    models.SubmissionStatus.UNDER_REVIEW,
                ]
            )
            submission = (
                db.query(models.Submission.id)
                .filter(
                    models.Submission.assignment_id == db_final.id,
                    models.Submission.user_id == uid,
                    models.Submission.status.in_(allowed_statuses),
                )
                .first()
            )
            if not submission:
                return "Final assignment must be completed before certification."

    return None


def check_course_completion(db: Session, user_id: int, course_id: int):
    """
    Evaluates completion rules.
    If conditions met, generates a Certificate if one doesn't exist.
    """
    course = db.query(models.Course).filter(models.Course.id == course_id).first()
    if not course:
        return None

    uid = str(user_id)

    # 1. Check if an active (non-revoked) certificate already exists
    existing_cert = db.query(models.Certificate).filter(
        models.Certificate.user_id == uid,
        models.Certificate.course_id == course_id,
        models.Certificate.revoked_at == None,
    ).first()

    if existing_cert:
        return existing_cert

    # 2-4. Check curriculum, assignment approval, and final assignment rules
    if get_curriculum_block_reason(db, uid, course):
        return None

    # --- SUCCESS! TRIGGER CERTIFICATE ---
    user = db.query(models.User).filter(models.User.id == uid).first()
    if not user:
        user = db.query(models.User).filter(models.User.email == uid).first()
    if not user:
        return None

    # Check paid certificate requirement and profile readiness
    from . import utils
    user_data = utils.fetch_user_membership(user.email)

    if course.is_certificate_paid and (course.certificate_price or 0) > 0:
        if not utils.is_active_member(user_data) and not has_paid_certificate(db, user.id, course_id):
            print(f"[completion_engine] Certificate payment required for course {course_id}, user {user.email}")
            return None

    if user_data:
        readiness = user_data.get("payment_readiness")
        if isinstance(readiness, dict) and readiness.get("ready") is False:
            print(f"[completion_engine] Profile explicitly not ready for certificate: {user.email}")
            return None

    cert_code = generate_certificate_code()

    new_cert = models.Certificate(
        user_id=user.id,
        course_id=course_id,
        certificate_code=cert_code,
        pdf_url=f"/media/{cert_code}.pdf",
    )
    db.add(new_cert)
    db.commit()
    db.refresh(new_cert)
    return new_cert
