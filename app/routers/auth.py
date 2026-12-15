from datetime import datetime
import logging
import os
from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, status
from fastapi.security import OAuth2PasswordRequestForm
from sqlalchemy.orm import Session
from app.clients.user_portal_client import user_portal_client, ServiceError
from app.clients.email_client import email_client
from .. import schemas, auth, utils, models, database

logger = logging.getLogger("svarp-lms-auth")

router = APIRouter(
    tags=["auth"],
)


async def _send_welcome_email_task(to_email: str, full_name: str):
    """Background task to dispatch welcome email via portal-email service."""
    frontend_url = os.getenv("FRONTEND_URL", "https://globalacademy.svarp.org").rstrip("/")
    try:
        await email_client.send_templated_email(
            template_slug="welcome-email",
            to_email=to_email,
            to_name=full_name,
            variables={
                "user_name": full_name or to_email.split("@")[0],
                "app_name": "SVARP Global Academy",
                "login_url": f"{frontend_url}/login",
            },
        )
        logger.info(f"Welcome email dispatched successfully for {to_email}")
    except Exception as e:
        logger.error(f"Failed to dispatch welcome email for {to_email}: {e}")


@router.post("/token", response_model=schemas.Token)
async def login_for_access_token(
    form_data: OAuth2PasswordRequestForm = Depends(),
    db: Session = Depends(database.get_db)
):
    try:
        auth_res = await user_portal_client.login(
            email=form_data.username,
            password=form_data.password,
        )
        token_str = auth_res.get("access_token")

        # Query local LMS user for accurate database role (instructor/admin/learner)
        db_user = db.query(models.User).filter(models.User.email == form_data.username).first()
        user_schema = None
        if db_user:
            user_schema = schemas.User(
                id=db_user.id,
                email=db_user.email,
                full_name=db_user.full_name or form_data.username.split("@")[0].title(),
                role=db_user.role or "learner",
                is_suspended=db_user.is_suspended,
                created_at=db_user.created_at,
            )

        return {
            "access_token": token_str,
            "refresh_token": token_str,
            "token_type": auth_res.get("token_type", "bearer"),
            "user": user_schema,
        }
    except HTTPException:
        raise
    except ServiceError as se:
        raise HTTPException(status_code=se.status_code, detail=se.detail)


@router.post("/refresh", response_model=schemas.Token)
async def refresh_access_token(token_data: schemas.TokenRefresh):
    local_claims = auth.decode_local_token(token_data.refresh_token)
    if local_claims:
        new_payload = {k: v for k, v in local_claims.items() if k != "exp"}
        new_token = auth.create_access_token(new_payload)
        return {
            "access_token": new_token,
            "refresh_token": new_token,
            "token_type": "bearer",
        }
    try:
        val = await user_portal_client.validate_token(token_data.refresh_token)
        if not val.get("is_valid"):
            raise HTTPException(status_code=401, detail="Invalid refresh token")
        return {
            "access_token": token_data.refresh_token,
            "refresh_token": token_data.refresh_token,
            "token_type": "bearer",
        }
    except HTTPException:
        raise
    except ServiceError as se:
        raise HTTPException(status_code=se.status_code, detail=se.detail)


@router.post("/otp/send")
async def send_otp(request: schemas.OTPGenerateSchema):
    """Generate & send numeric OTP code via portal-email service."""
    email_clean = request.email.strip().lower()
    if not email_clean or "@" not in email_clean:
        raise HTTPException(status_code=400, detail="Please provide a valid email address")
    try:
        return await email_client.generate_otp(
            identifier=email_clean,
            purpose=request.purpose,
            app_name="SVARP Global Academy",
            template_slug="otp-verification",
        )
    except HTTPException:
        raise
    except ServiceError as se:
        raise HTTPException(status_code=se.status_code, detail=se.detail)


@router.post("/otp/verify", response_model=schemas.Token)
async def verify_otp(request: schemas.OTPVerifySchema, db: Session = Depends(database.get_db)):
    """Verify numeric OTP code via portal-email service and issue LMS JWT."""
    email_clean = request.email.strip().lower()
    if not email_clean or "@" not in email_clean:
        raise HTTPException(status_code=400, detail="Please provide a valid email address")

    try:
        verify_res = await email_client.verify_otp(
            identifier=email_clean,
            otp_code=request.otp_code,
            purpose=request.purpose,
        )
        if not verify_res.get("verified"):
            raise HTTPException(
                status_code=400,
                detail=verify_res.get("message", "Invalid or expired OTP code"),
            )

        # Look up user in Central User Portal & local LMS DB
        portal_user = None
        try:
            portal_user = await user_portal_client.get_user(email=email_clean)
        except ServiceError as se:
            if se.status_code not in (404, 400):
                raise

        db_user = db.query(models.User).filter(models.User.email == email_clean).first()
        if not portal_user and not db_user:
            raise HTTPException(
                status_code=404,
                detail="No account found with this email. Please sign up first.",
            )

        user_id = str((portal_user or {}).get("user_id") or db_user.id)
        portal_roles = (portal_user or {}).get("roles", [])
        full_name = (
            (db_user.full_name if db_user else None)
            or (portal_user or {}).get("full_name")
            or email_clean.split("@")[0].title()
        )
        if db_user:
            if not db_user.is_active:
                raise HTTPException(status_code=400, detail="Inactive user")
            primary_role = db_user.role or ("admin" if "admin" in portal_roles else "learner")
        else:
            primary_role = "admin" if "admin" in portal_roles else "learner"
            db_user = models.User(
                id=user_id,
                email=email_clean,
                full_name=full_name,
                role=primary_role,
                is_active=True,
                is_suspended=False,
                hashed_password="",
            )
            db.add(db_user)
            db.commit()
            db.refresh(db_user)

        roles_claim = list({primary_role, *portal_roles})
        token_str = auth.create_access_token(
            data={
                "sub": user_id,
                "email": email_clean,
                "name": full_name,
                "role": primary_role,
                "roles": roles_claim,
            }
        )
        user_schema = schemas.User(
            id=db_user.id,
            email=db_user.email,
            full_name=db_user.full_name or full_name,
            role=primary_role,
            is_suspended=db_user.is_suspended,
            created_at=db_user.created_at or datetime.utcnow(),
        )
        return {
            "access_token": token_str,
            "refresh_token": token_str,
            "token_type": "bearer",
            "user": user_schema,
        }
    except HTTPException:
        raise
    except ServiceError as se:
        raise HTTPException(status_code=se.status_code, detail=se.detail)


@router.post("/register", response_model=schemas.User)
async def register_user(
    user: schemas.UserCreate,
    background_tasks: BackgroundTasks,
    db: Session = Depends(database.get_db),
):
    if not user.otp_code:
        raise HTTPException(status_code=400, detail="OTP verification code is required for registration")

    email_clean = user.email.strip().lower()
    try:
        verify_res = await email_client.verify_otp(
            identifier=email_clean,
            otp_code=user.otp_code,
            purpose="signup",
        )
        if not verify_res.get("verified"):
            raise HTTPException(
                status_code=400,
                detail=verify_res.get("message", "Invalid or expired OTP code"),
            )

        full_name = user.full_name or email_clean.split("@")[0].title()
        is_instructor_app = user.role in ["instructor", "instructor_pending"] or bool(user.specialty) or bool(user.bio)
        assigned_role = "instructor_pending" if is_instructor_app else "learner"

        portal_user = await user_portal_client.create_user(
            email=email_clean,
            password=user.password,
            full_name=full_name,
            roles=["learner"],
        )
        user_id = str(portal_user.get("user_id"))
        roles = portal_user.get("roles", [])
        primary_role = "admin" if "admin" in roles else assigned_role

        # Sync user to local LMS DB
        db_user = db.query(models.User).filter(models.User.id == user_id).first()
        if not db_user:
            db_user = models.User(
                id=user_id,
                email=email_clean,
                full_name=full_name,
                role=primary_role,
                is_active=True,
                is_suspended=False,
                hashed_password=""
            )
            db.add(db_user)
        else:
            db_user.role = primary_role
        
        # If instructor application, create application record
        if is_instructor_app:
            existing_app = db.query(models.InstructorApplication).filter(models.InstructorApplication.user_id == user_id).first()
            if not existing_app:
                app_record = models.InstructorApplication(
                    user_id=user_id,
                    specialty=user.specialty,
                    bio=user.bio,
                    status=models.InstructorApplicationStatus.PENDING,
                )
                db.add(app_record)
        
        db.commit()
        background_tasks.add_task(_send_welcome_email_task, email_clean, full_name)

        return schemas.User(
            id=user_id,
            email=portal_user.get("email") or email_clean,
            full_name=portal_user.get("full_name") or full_name,
            role=primary_role,
            is_suspended=False,
            created_at=datetime.utcnow(),
        )
    except HTTPException:
        raise
    except ServiceError as se:
        # Check if the user already exists on the portal
        try:
            existing_user = await user_portal_client.get_user(email=user.email)
            if existing_user and existing_user.get("user_id"):
                user_id = str(existing_user.get("user_id"))
                roles = existing_user.get("roles", [])
                primary_role = "admin" if "admin" in roles else ("instructor_pending" if user.role == "instructor" else "learner")
                
                db_user = db.query(models.User).filter(models.User.id == user_id).first()
                if not db_user:
                    db_user = models.User(
                        id=user_id,
                        email=user.email,
                        full_name=existing_user.get("full_name") or full_name,
                        role=primary_role,
                        is_active=True,
                        is_suspended=False,
                        hashed_password=""
                    )
                    db.add(db_user)
                    db.commit()

                return schemas.User(
                    id=user_id,
                    email=existing_user.get("email"),
                    full_name=existing_user.get("full_name") or full_name,
                    role=db_user.role if db_user else primary_role,
                    is_suspended=False,
                    created_at=datetime.utcnow(),
                )
        except Exception:
            pass

        if se.status_code == 400:
            raise HTTPException(status_code=400, detail="This email is already registered. Please log in.")
        raise HTTPException(status_code=se.status_code, detail=se.detail)
    except Exception as e:
        raise HTTPException(status_code=400, detail=f"Registration could not be completed: {str(e)}")


@router.get("/users/me", response_model=schemas.User)
async def read_users_me(current_user: schemas.User = Depends(auth.get_current_user)):
    user_data = utils.fetch_user_membership(current_user.email)
    current_user.membership = user_data.get("membership") if user_data else None
    current_user.profile_picture_url = "/media/profile-picture" if (user_data and user_data.get("profile_picture_path")) else None
    return current_user
