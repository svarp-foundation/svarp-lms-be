import os
import sys
import unittest
from unittest.mock import patch

# Ensure isolated in-memory SQLite database before importing app modules
os.environ["DATABASE_URL"] = "sqlite:///:memory:"

BACKEND_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if BACKEND_DIR not in sys.path:
    sys.path.insert(0, BACKEND_DIR)

from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app import completion_engine, models, schemas, utils
from app.database import Base
from app.routers import course_payments, instructor, learner, webhooks
from app.services import course_service


class CertificationRulesTestCase(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine(
            "sqlite:///:memory:",
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
        )
        Base.metadata.create_all(bind=self.engine)
        self.SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=self.engine)
        self.db = self.SessionLocal()
        utils._membership_cache.clear()

        self.instructor = models.User(
            id="inst-1",
            email="inst@example.com",
            full_name="Instructor One",
            role=models.UserRole.INSTRUCTOR.value,
        )
        self.learner = models.User(
            id="learner-1",
            email="learner@example.com",
            full_name="Learner One",
            role=models.UserRole.LEARNER.value,
        )
        self.db.add_all([self.instructor, self.learner])
        self.db.commit()

    def tearDown(self):
        self.db.close()
        Base.metadata.drop_all(bind=self.engine)
        self.engine.dispose()

    def _create_course(
        self,
        *,
        require_all_lessons_completed=True,
        require_assignment_approval=False,
        is_paid=False,
        price=0.0,
        is_certificate_paid=False,
        certificate_price=0.0,
        with_assignment=True,
    ):
        course = models.Course(
            title="Test Course",
            description="Test",
            status=models.CourseStatus.PUBLISHED.value,
            passing_score=70,
            require_all_lessons_completed=require_all_lessons_completed,
            require_assignment_approval=require_assignment_approval,
            is_paid=is_paid,
            price=price,
            is_certificate_paid=is_certificate_paid,
            certificate_price=certificate_price,
            instructor_id=self.instructor.id,
        )
        self.db.add(course)
        self.db.flush()

        mod = models.Module(course_id=course.id, title="Module 1", order=1)
        self.db.add(mod)
        self.db.flush()

        l1 = models.Lesson(
            module_id=mod.id,
            title="Lesson 1",
            content="Body",
            lesson_type=models.LessonType.TEXT.value,
            order=1,
        )
        self.db.add(l1)
        self.db.flush()

        l2 = None
        assignment = None
        if with_assignment:
            l2 = models.Lesson(
                module_id=mod.id,
                title="Assignment 1",
                content="Submit work",
                lesson_type=models.LessonType.ASSIGNMENT.value,
                order=2,
            )
            self.db.add(l2)
            self.db.flush()

            assignment = models.Assignment(
                course_id=course.id,
                lesson_id=l2.id,
                title="Assignment 1",
                description="Do the task",
            )
            self.db.add(assignment)
            self.db.flush()

        enrollment = models.Enrollment(user_id=self.learner.id, course_id=course.id)
        self.db.add(enrollment)
        self.db.commit()
        return course, l1, l2, assignment

    @patch("app.utils.fetch_user_membership", return_value=None)
    def test_require_all_lessons_enforced_when_true(self, _mock_mem):
        course, l1, _l2, _asgn = self._create_course(
            require_all_lessons_completed=True,
            with_assignment=True,
        )
        # Complete only lesson 1 of 2 (50%)
        self.db.add(models.LessonCompletion(user_id=self.learner.id, lesson_id=l1.id))
        self.db.commit()

        self.assertIsNone(completion_engine.check_course_completion(self.db, self.learner.id, course.id))
        with self.assertRaises(HTTPException) as ctx:
            learner.claim_course_certificate(course.id, db=self.db, current_user=self.learner)
        self.assertEqual(ctx.exception.status_code, 400)

    @patch("app.utils.fetch_user_membership", return_value=None)
    def test_require_all_lessons_false_allows_certificate_under_100(self, _mock_mem):
        course, l1, _l2, _asgn = self._create_course(
            require_all_lessons_completed=False,
            with_assignment=True,
        )
        self.db.add(models.LessonCompletion(user_id=self.learner.id, lesson_id=l1.id))
        self.db.commit()

        content = learner.get_course_content(course.id, db=self.db, current_user=self.learner)
        self.assertEqual(content.progress, 50)
        self.assertTrue(content.certificate_eligible)
        self.assertIsNone(content.certificate_block_reason)

        res = learner.claim_course_certificate(course.id, db=self.db, current_user=self.learner)
        self.assertTrue(res["certificate_code"].startswith("SVARP-"))

    @patch("app.utils.fetch_user_membership", return_value=None)
    def test_require_assignment_approval_waits_for_instructor_and_handles_rejection(self, _mock_mem):
        course, l1, l2, asgn = self._create_course(
            require_all_lessons_completed=True,
            require_assignment_approval=True,
            with_assignment=True,
        )
        self.db.add(models.LessonCompletion(user_id=self.learner.id, lesson_id=l1.id))
        sub = models.Submission(
            assignment_id=asgn.id,
            user_id=self.learner.id,
            content="My answer",
            status=models.SubmissionStatus.SUBMITTED.value,
        )
        self.db.add(sub)
        self.db.commit()

        # Progress is 100% (lesson 1 done + lesson 2 submitted), but assignment is NOT approved yet
        content = learner.get_course_content(course.id, db=self.db, current_user=self.learner)
        self.assertEqual(content.progress, 100)
        self.assertFalse(content.certificate_eligible)
        self.assertIn("approved", content.certificate_block_reason)

        # Auto completion must not issue cert
        self.assertIsNone(completion_engine.check_course_completion(self.db, self.learner.id, course.id))

        # Manual claim must NOT bypass approval!
        with self.assertRaises(HTTPException) as ctx:
            learner.claim_course_certificate(course.id, db=self.db, current_user=self.learner)
        self.assertEqual(ctx.exception.status_code, 400)

        # Instructor approves submission -> certificate is issued
        instructor.review_instructor_submission(
            submission_id=sub.id,
            review_data=schemas.SubmissionReview(status="approved", grade=90, feedback="Good"),
            db=self.db,
            current_user=self.instructor,
        )
        cert = self.db.query(models.Certificate).filter(
            models.Certificate.user_id == self.learner.id,
            models.Certificate.course_id == course.id,
            models.Certificate.revoked_at == None,
        ).first()
        self.assertIsNotNone(cert)

        # Instructor rejects later -> LessonCompletion removed & certificate revoked
        instructor.review_instructor_submission(
            submission_id=sub.id,
            review_data=schemas.SubmissionReview(status="rejected", grade=30, feedback="Needs rework"),
            db=self.db,
            current_user=self.instructor,
        )
        active_cert = self.db.query(models.Certificate).filter(
            models.Certificate.user_id == self.learner.id,
            models.Certificate.course_id == course.id,
            models.Certificate.revoked_at == None,
        ).first()
        self.assertIsNone(active_cert)
        l2_comp = self.db.query(models.LessonCompletion).filter(
            models.LessonCompletion.user_id == self.learner.id,
            models.LessonCompletion.lesson_id == l2.id,
        ).first()
        self.assertIsNone(l2_comp)

        # Re-approval issues a new certificate
        instructor.review_instructor_submission(
            submission_id=sub.id,
            review_data=schemas.SubmissionReview(status="approved", grade=85, feedback="Fixed"),
            db=self.db,
            current_user=self.instructor,
        )
        reissued = self.db.query(models.Certificate).filter(
            models.Certificate.user_id == self.learner.id,
            models.Certificate.course_id == course.id,
            models.Certificate.revoked_at == None,
        ).first()
        self.assertIsNotNone(reissued)

    @patch("app.utils.fetch_user_membership", return_value=None)
    def test_paid_certificate_ignores_course_enrollment_payment(self, _mock_mem):
        course, l1, _l2, _asgn = self._create_course(
            require_all_lessons_completed=True,
            is_paid=True,
            price=999.0,
            is_certificate_paid=True,
            certificate_price=499.0,
            with_assignment=False,
        )
        # Paid for course enrollment (NOT certificate)
        self.db.add(models.CoursePayment(
            user_id=self.learner.id,
            course_id=course.id,
            payment_id="order_enroll_1",
            amount=1178.82,
            status="success",
            payment_type="course_enrollment",
        ))
        self.db.add(models.LessonCompletion(user_id=self.learner.id, lesson_id=l1.id))
        self.db.commit()

        content = learner.get_course_content(course.id, db=self.db, current_user=self.learner)
        self.assertTrue(content.certificate_eligible)
        self.assertFalse(content.is_certificate_purchased)
        self.assertTrue(content.certificate_locked_for_payment)

        with self.assertRaises(HTTPException) as ctx:
            learner.claim_course_certificate(course.id, db=self.db, current_user=self.learner)
        self.assertEqual(ctx.exception.status_code, 402)

        # Paying specifically for certificate unlocks it
        self.db.add(models.CoursePayment(
            user_id=self.learner.id,
            course_id=course.id,
            payment_id="order_cert_1",
            amount=588.82,
            status="success",
            payment_type="certificate",
        ))
        self.db.commit()

        res = learner.claim_course_certificate(course.id, db=self.db, current_user=self.learner)
        self.assertTrue(res["certificate_code"].startswith("SVARP-"))

    def test_paid_certificate_rejects_zero_price_on_create(self):
        with self.assertRaises(HTTPException) as ctx:
            instructor.create_instructor_course(
                course=schemas.CourseCreate(
                    title="Invalid Paid Cert",
                    description="Test",
                    is_certificate_paid=True,
                    certificate_price=0.0,
                ),
                db=self.db,
                current_user=self.instructor,
            )
        self.assertEqual(ctx.exception.status_code, 400)

    @patch("app.utils.fetch_user_membership", return_value={"payment_readiness": {"ready": False}})
    def test_claim_certificate_does_not_bypass_profile_readiness(self, _mock_mem):
        course, l1, _l2, _asgn = self._create_course(
            require_all_lessons_completed=True,
            with_assignment=False,
        )
        self.db.add(models.LessonCompletion(user_id=self.learner.id, lesson_id=l1.id))
        self.db.commit()

        with self.assertRaises(HTTPException) as ctx:
            learner.claim_course_certificate(course.id, db=self.db, current_user=self.learner)
        self.assertEqual(ctx.exception.status_code, 403)

    @patch("app.utils.fetch_user_membership", return_value=None)
    def test_webhook_certificate_payment_triggers_completion(self, _mock_mem):
        import asyncio
        import json
        from starlette.requests import Request

        course, l1, _l2, _asgn = self._create_course(
            require_all_lessons_completed=True,
            is_certificate_paid=True,
            certificate_price=499.0,
            with_assignment=False,
        )
        self.db.add(models.LessonCompletion(user_id=self.learner.id, lesson_id=l1.id))
        self.db.add(models.CoursePayment(
            user_id=self.learner.id,
            course_id=course.id,
            payment_id="order_webhook_cert_1",
            amount=588.82,
            status="created",
            payment_type="certificate",
        ))
        self.db.commit()

        payload = json.dumps({
            "event": "payment.success",
            "data": {"razorpay_order_id": "order_webhook_cert_1"},
        }).encode("utf-8")

        async def receive():
            return {"type": "http.request", "body": payload, "more_body": False}

        scope = {"type": "http", "method": "POST", "path": "/webhooks/payment", "headers": []}
        req = Request(scope, receive=receive)

        res = asyncio.run(webhooks.payment_webhook(req, db=self.db))
        self.assertEqual(res["status"], "success")

        cert = self.db.query(models.Certificate).filter(
            models.Certificate.user_id == self.learner.id,
            models.Certificate.course_id == course.id,
            models.Certificate.revoked_at == None,
        ).first()
        self.assertIsNotNone(cert)

    def test_bulk_import_persists_completion_flags(self):
        parsed_course = {
            "title": "Imported Flags Course",
            "description": "Desc",
            "require_all_lessons_completed": "false",
            "require_assignment_approval": "true",
        }
        created = course_service.create_course_from_parsed_data(
            self.db,
            parsed_course,
            [],
            instructor_id=self.instructor.id,
        )
        self.assertFalse(created.require_all_lessons_completed)
        self.assertTrue(created.require_assignment_approval)


if __name__ == "__main__":
    unittest.main()
