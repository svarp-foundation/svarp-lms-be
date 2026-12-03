import os
import sys
import unittest
from datetime import datetime, timedelta

os.environ["DATABASE_URL"] = "sqlite:///:memory:"

BACKEND_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if BACKEND_DIR not in sys.path:
    sys.path.insert(0, BACKEND_DIR)

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app import models
from app.database import Base
from app.services import admin_service


class AdminAnalyticsServiceTestCase(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine(
            "sqlite:///:memory:",
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
        )
        Base.metadata.create_all(bind=self.engine)
        self.SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=self.engine)
        self.db = self.SessionLocal()
        admin_service.invalidate_analytics_cache()

        now = datetime.utcnow()
        old_date = now - timedelta(days=90)

        self.instructor = models.User(
            id="inst-1",
            email="inst@example.com",
            full_name="Instructor One",
            role=models.UserRole.INSTRUCTOR.value,
        )
        self.learner1 = models.User(
            id="learner-1",
            email="l1@example.com",
            full_name="Learner One",
            role=models.UserRole.LEARNER.value,
            created_at=old_date,
        )
        self.learner2 = models.User(
            id="learner-2",
            email="l2@example.com",
            full_name="Learner Two",
            role=models.UserRole.LEARNER.value,
            created_at=now - timedelta(days=2),
        )
        self.db.add_all([self.instructor, self.learner1, self.learner2])
        self.db.flush()

        self.course = models.Course(
            title="Python Bootcamp",
            description="Learn Python",
            status=models.CourseStatus.PUBLISHED.value,
            is_paid=True,
            price=1000.0,
            is_certificate_paid=True,
            certificate_price=500.0,
            instructor_id=self.instructor.id,
        )
        self.db.add(self.course)
        self.db.flush()

        mod = models.Module(course_id=self.course.id, title="M1", order=1)
        self.db.add(mod)
        self.db.flush()

        lesson = models.Lesson(
            module_id=mod.id,
            title="L1",
            content="Content",
            lesson_type=models.LessonType.ASSIGNMENT.value,
            order=1,
        )
        self.db.add(lesson)
        self.db.flush()

        asgn = models.Assignment(
            course_id=self.course.id,
            lesson_id=lesson.id,
            title="Test 1",
            description="Desc",
        )
        self.db.add(asgn)
        self.db.flush()

        # Enrollments
        self.db.add_all([
            models.Enrollment(user_id=self.learner1.id, course_id=self.course.id, enrolled_at=old_date),
            models.Enrollment(user_id=self.learner2.id, course_id=self.course.id, enrolled_at=now - timedelta(days=1)),
        ])

        # Payments: 1 old course enrollment, 1 recent certificate unlock
        self.db.add_all([
            models.CoursePayment(
                user_id=self.learner1.id,
                course_id=self.course.id,
                payment_id="ord_old_course",
                amount=1180.0,
                status="success",
                payment_type="course_enrollment",
                created_at=old_date,
            ),
            models.CoursePayment(
                user_id=self.learner2.id,
                course_id=self.course.id,
                payment_id="ord_recent_cert",
                amount=590.0,
                status="success",
                payment_type="certificate",
                created_at=now - timedelta(days=1),
            ),
        ])

        # 1 pending review submission + 1 approved submission
        self.db.add_all([
            models.Submission(
                assignment_id=asgn.id,
                user_id=self.learner1.id,
                status=models.SubmissionStatus.SUBMITTED.value,
                submitted_at=now - timedelta(days=1),
            ),
            models.Submission(
                assignment_id=asgn.id,
                user_id=self.learner2.id,
                status=models.SubmissionStatus.APPROVED.value,
                grade=90,
                submitted_at=now - timedelta(days=1),
            ),
        ])
        self.db.commit()

    def tearDown(self):
        self.db.close()
        Base.metadata.drop_all(bind=self.engine)
        self.engine.dispose()

    def test_revenue_split_and_pending_reviews_all_time(self):
        data = admin_service.get_admin_analytics(self.db, force_refresh=True, range_key="all")
        summary = data["summary"]

        self.assertEqual(data["range"], "all")
        self.assertEqual(summary["total_revenue"], 1770.0)
        self.assertEqual(summary["course_revenue"], 1180.0)
        self.assertEqual(summary["certificate_revenue"], 590.0)
        self.assertEqual(summary["course_paid_orders"], 1)
        self.assertEqual(summary["certificate_paid_orders"], 1)
        self.assertEqual(summary["total_paid_orders"], 2)
        self.assertEqual(summary["pending_reviews_count"], 1)

        course_row = data["course_analytics"][0]
        self.assertEqual(course_row["course_revenue"], 1180.0)
        self.assertEqual(course_row["certificate_revenue"], 590.0)
        self.assertEqual(course_row["revenue"], 1770.0)
        self.assertEqual(len(data["engagement"]["courses_needing_attention"]), 1)

    def test_30d_range_filters_old_orders_and_returns_30_daily_buckets(self):
        data = admin_service.get_admin_analytics(self.db, force_refresh=True, range_key="30d")
        summary = data["summary"]

        self.assertEqual(data["range"], "30d")
        self.assertEqual(summary["total_revenue"], 590.0)
        self.assertEqual(summary["course_revenue"], 0.0)
        self.assertEqual(summary["certificate_revenue"], 590.0)
        self.assertEqual(summary["total_enrollments"], 1)
        self.assertEqual(len(data["monthly_trends"]), 30)


if __name__ == "__main__":
    unittest.main()

