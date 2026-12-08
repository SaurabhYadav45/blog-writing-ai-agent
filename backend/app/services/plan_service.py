"""
Subscription plan enforcement and lifecycle service.
Handles plan constants, expiration checks, and automatic demotion from Pro to Free
while revoking Pro-only entitlements and restoring Free tier defaults.
"""

from datetime import datetime, timezone
from typing import Optional
from sqlmodel import Session

from app.core import llm_models
from app.models.user import User

FREE_PLAN_NAME = "Free"
PRO_PLAN_NAME = "Pro"

FREE_PLAN_CREDITS = 1
PRO_PLAN_CREDITS = 20

ALLOWED_FREE_PERSONAS = frozenset({"Casual", "Professional", "Humorous", "Technical"})
PRO_IMAGE_MODELS = frozenset({llm_models.IMAGE_MODEL_OPENAI, llm_models.IMAGE_MODEL_GEMINI})


def is_plan_expired(user: User, now: Optional[datetime] = None) -> bool:
    """
    Returns True if the user's Pro plan has a set expiration timestamp that is in the past (or now).
    """
    if user.plan_name != PRO_PLAN_NAME or user.plan_expires_at is None:
        return False

    current_time = now or datetime.now(timezone.utc)
    expires_at = user.plan_expires_at
    expires_at_aware = expires_at if expires_at.tzinfo else expires_at.replace(tzinfo=timezone.utc)
    return expires_at_aware <= current_time


def sync_user_plan_status(user: User, session: Session, now: Optional[datetime] = None) -> User:
    """
    Checks whether a user's Pro plan has expired.
    If expired, demotes the user to the Free plan, revokes Pro-only credits and custom
    brand persona, clears plan_expires_at, and applies Free plan defaults.
    """
    changed = False

    if is_plan_expired(user, now=now):
        user.plan_name = FREE_PLAN_NAME
        user.credits = FREE_PLAN_CREDITS
        user.plan_expires_at = None
        if user.brand_persona and user.brand_persona not in ALLOWED_FREE_PERSONAS:
            user.brand_persona = None
        changed = True
    elif user.plan_name != PRO_PLAN_NAME and user.plan_expires_at is not None:
        user.plan_expires_at = None
        changed = True

    if changed:
        session.add(user)
        session.commit()
        session.refresh(user)

    return user
