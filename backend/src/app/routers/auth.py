# app/router/auth.py
from fastapi import APIRouter, HTTPException, status, Depends, Request
from app.schemas.auth import (
    RegisterIn, LoginIn, TokenOut, VerifyCodeIn, MessageOut,
    ForgotPasswordIn, ResetPasswordIn,
)
from app.core.security import create_access_token
from app.service.google_auth_service import process_google_login
from app.service import auth_service
from app.service import guest_service
from app.service import password_reset_service
from app.core.auth import get_current_user_id

router = APIRouter(prefix="/auth", tags=["auth"])


@router.post("/register", response_model=MessageOut)
def register(data: RegisterIn, request: Request):
    # Per-IP rate limit, checked before pending_registrations is touched at all.
    client_ip = request.client.host if request.client else "unknown"
    auth_service.enforce_register_rate_limit(client_ip)
    # Shared by signup and resend: idempotent, writes to pending_registrations only.
    return auth_service.request_verification_code(data)


@router.post("/register/verify", response_model=TokenOut)
def verify_registration(data: VerifyCodeIn):
    user_id = auth_service.verify_registration_code(data)
    return TokenOut(access_token=create_access_token(subject=user_id))


@router.post("/login", response_model=TokenOut)
def login(data: LoginIn, request: Request):
    client_ip = request.client.host if request.client else "unknown"
    user_id = auth_service.authenticate_user(data, client_ip)

    if not user_id:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password",
        )

    return TokenOut(access_token=create_access_token(subject=user_id))


# @router.get("/google", response_model=TokenOut)
# async def google_auth_callback(code: str):
#     #  Google service
#     user_id = await process_google_login(code)
#
#     if not user_id:
#         raise HTTPException(
#             status_code=status.HTTP_400_BAD_REQUEST,
#             detail="Google authentication failed"
#         )
#
#     return TokenOut(access_token=create_access_token(subject=user_id))


# Same answer whether the email exists or not, so this page can't be used
# to find out who has an account (account enumeration).
FORGOT_PASSWORD_MESSAGE = "If an account with that email exists, we sent a reset link."


@router.post("/forgot-password")
def forgot_password(data: ForgotPasswordIn):
    password_reset_service.request_password_reset(data.email)
    return {"message": FORGOT_PASSWORD_MESSAGE}


@router.post("/reset-password")
def reset_password(data: ResetPasswordIn):
    try:
        password_reset_service.reset_password(data.token, data.new_password)
    except password_reset_service.ResetTokenError as e:
        raise HTTPException(status_code=400, detail=str(e))
    return {"message": "Your password has been changed. You can log in now."}


@router.post("/guest", response_model=TokenOut)
def guest_login():
    """Continue as guest: a temporary account with a demo device, valid for 24 hours."""
    try:
        user_id = guest_service.create_guest_user()
    except guest_service.GuestSetupError:
        raise HTTPException(status_code=503, detail="Guest mode isn't available right now.")
    return TokenOut(
        access_token=create_access_token(
            subject=user_id, expires_minutes=guest_service.GUEST_TOKEN_MINUTES
        )
    )


@router.get("/me")
def get_me(user_id: str = Depends(get_current_user_id)):
    user_info = auth_service.get_current_user_info(user_id)
    if not user_info:
        raise HTTPException(status_code=404, detail="User not found")
    # Tell the frontend if this is a guest, and how many messages are left
    if guest_service.is_guest(user_info):
        user_info = {
            **user_info,
            "is_guest": True,
            "guest_messages_left": guest_service.guest_messages_left(user_id),
        }
    return user_info