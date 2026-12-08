from datetime import datetime, timedelta, timezone

import pytest
from fastapi import HTTPException
from fastapi.security import OAuth2PasswordRequestForm
from sqlmodel import Session
from starlette.requests import Request

from app.api.deps import get_current_user, get_current_user_from_query
from app.api.routes.auth import login
from app.api.routes.blogs import (
    BlogGenerateRequest,
    PublishRequest,
    RegenerateRequest,
    available_models,
    generate_blog,
    promote_on_linkedin,
    publish_blog_endpoint,
    regenerate_selection,
)
from app.api.routes.users import get_user_dashboard, read_users_me, update_user_me
from app.core.security import get_password_hash
from app.models.blog import Blog
from app.models.user import User, UserUpdate
from app.services.plan_service import is_plan_expired, sync_user_plan_status


def _dummy_request() -> Request:
    return Request({"type": "http", "method": "POST", "path": "/", "headers": []})


def _login_and_get_token(session: Session, email: str) -> str:
    form = OAuth2PasswordRequestForm(username=email, password="StrongPassword123!")
    result = login(request=_dummy_request(), session=session, form_data=form)
    return result["access_token"]


def test_plan_service_expiration_detection(session: Session):
    now = datetime.now(timezone.utc)
    expired_user = User(
        email="unit_expired@example.com",
        hashed_password=get_password_hash("StrongPassword123!"),
        is_verified=True,
        is_active=True,
        plan_name="Pro",
        credits=15,
        plan_expires_at=(now - timedelta(days=1)).replace(tzinfo=None),
        brand_persona="Custom Voice",
    )
    session.add(expired_user)
    session.commit()
    session.refresh(expired_user)

    assert is_plan_expired(expired_user, now=now) is True
    sync_user_plan_status(expired_user, session, now=now)
    assert expired_user.plan_name == "Free"
    assert expired_user.credits == 1
    assert expired_user.plan_expires_at is None
    assert expired_user.brand_persona is None


def test_active_pro_plan_is_preserved(session: Session):
    future_expiry = (datetime.now(timezone.utc) + timedelta(days=15)).replace(tzinfo=None)
    user = User(
        email="activepro@example.com",
        full_name="Active Pro",
        hashed_password=get_password_hash("StrongPassword123!"),
        is_verified=True,
        is_active=True,
        plan_name="Pro",
        credits=18,
        plan_expires_at=future_expiry,
        brand_persona="Write like a witty principal engineer",
    )
    session.add(user)
    session.commit()
    session.refresh(user)

    token = _login_and_get_token(session, "activepro@example.com")
    current_user = get_current_user(session=session, token=token)

    me_data = read_users_me(current_user=current_user)
    assert me_data.plan_name == "Pro"
    assert me_data.credits == 18
    assert me_data.plan_expires_at is not None
    assert me_data.brand_persona == "Write like a witty principal engineer"

    dash_data = get_user_dashboard(current_user=current_user, session=session)
    assert dash_data["current_plan"] == "Pro"
    assert dash_data["total_credits_per_account"] == 20
    assert dash_data["plan_expires_at"] is not None


def test_expired_pro_plan_demotes_on_login_and_revokes_pro_features(session: Session):
    past_expiry = (datetime.now(timezone.utc) - timedelta(days=5)).replace(tzinfo=None)
    user = User(
        email="expiredpro@example.com",
        full_name="Expired Pro",
        hashed_password=get_password_hash("StrongPassword123!"),
        is_verified=True,
        is_active=True,
        plan_name="Pro",
        credits=14,
        plan_expires_at=past_expiry,
        brand_persona="Custom Pro Voice",
    )
    session.add(user)
    session.commit()
    session.refresh(user)

    blog = Blog(
        user_id=user.id,
        topic="Test Expiration",
        tone="Professional",
        audience="Developers",
        status="COMPLETED",
        markdown_content="# Test",
        published_url="https://example.com/post",
    )
    session.add(blog)
    session.commit()
    session.refresh(blog)

    # Login should immediately demote the expired Pro user to Free
    token = _login_and_get_token(session, "expiredpro@example.com")
    session.refresh(user)
    assert user.plan_name == "Free"
    assert user.credits == 1
    assert user.plan_expires_at is None
    assert user.brand_persona is None

    current_user = get_current_user(session=session, token=token)
    dash_data = get_user_dashboard(current_user=current_user, session=session)
    assert dash_data["current_plan"] == "Free"
    assert dash_data["remaining_credits"] == 1
    assert dash_data["total_credits_per_account"] == 1
    assert dash_data["plan_expires_at"] is None

    # Pro models are excluded from catalog
    models_data = available_models(current_user=current_user)
    provider_ids = {p["id"] for p in models_data["providers"]}
    assert "anthropic" not in provider_ids
    assert "gemini" not in provider_ids

    # Pro text model blocked
    with pytest.raises(HTTPException) as exc_text:
        generate_blog(
            request=_dummy_request(),
            payload=BlogGenerateRequest(
                topic="AI",
                tone="Professional",
                audience="Intermediate",
                model_name="anthropic",
            ),
            session=session,
            current_user=current_user,
        )
    assert exc_text.value.status_code == 403

    # Pro image model blocked
    with pytest.raises(HTTPException) as exc_img:
        generate_blog(
            request=_dummy_request(),
            payload=BlogGenerateRequest(
                topic="AI",
                tone="Professional",
                audience="Intermediate",
                model_name="openai",
                image_model_name="gpt-image-2.6-flare",
            ),
            session=session,
            current_user=current_user,
        )
    assert exc_img.value.status_code == 403

    # Custom brand persona update blocked
    with pytest.raises(HTTPException) as exc_persona:
        update_user_me(
            user_in=UserUpdate(brand_persona="Pirate Voice"),
            session=session,
            current_user=current_user,
        )
    assert exc_persona.value.status_code == 403

    # Regeneration, CMS publish, LinkedIn promotion blocked
    with pytest.raises(HTTPException) as exc_regen:
        regenerate_selection(
            blog_id=blog.id,
            payload=RegenerateRequest(
                selected_text="Test",
                prompt="Improve",
                model_name="openai",
                full_text="# Test",
            ),
            session=session,
            current_user=current_user,
        )
    assert exc_regen.value.status_code == 403

    with pytest.raises(HTTPException) as exc_pub:
        publish_blog_endpoint(
            blog_id=blog.id,
            payload=PublishRequest(platform="wordpress"),
            session=session,
            current_user=current_user,
        )
    assert exc_pub.value.status_code == 403

    with pytest.raises(HTTPException) as exc_li:
        promote_on_linkedin(
            blog_id=blog.id,
            session=session,
            current_user=current_user,
        )
    assert exc_li.value.status_code == 403


def test_expired_pro_preserves_standard_free_persona_and_grants_free_credit(session: Session):
    past_expiry = (datetime.now(timezone.utc) - timedelta(seconds=10)).replace(tzinfo=None)
    user = User(
        email="expiredstandard@example.com",
        full_name="Expired Standard Persona",
        hashed_password=get_password_hash("StrongPassword123!"),
        is_verified=True,
        is_active=True,
        plan_name="Pro",
        credits=0,
        plan_expires_at=past_expiry,
        brand_persona="Technical",
    )
    session.add(user)
    session.commit()
    session.refresh(user)

    token = _login_and_get_token(session, "expiredstandard@example.com")
    current_user = get_current_user(session=session, token=token)
    assert current_user.plan_name == "Free"
    assert current_user.credits == 1
    assert current_user.plan_expires_at is None
    assert current_user.brand_persona == "Technical"


def test_expired_pro_demotes_mid_session_on_authenticated_dependencies(session: Session):
    future_expiry = (datetime.now(timezone.utc) + timedelta(days=10)).replace(tzinfo=None)
    user = User(
        email="midsession@example.com",
        full_name="Mid Session",
        hashed_password=get_password_hash("StrongPassword123!"),
        is_verified=True,
        is_active=True,
        plan_name="Pro",
        credits=19,
        plan_expires_at=future_expiry,
        brand_persona="Custom Mid-Session Persona",
    )
    session.add(user)
    session.commit()
    session.refresh(user)

    token = _login_and_get_token(session, "midsession@example.com")

    # Simulate expiry occurring while token is already issued
    user.plan_expires_at = (datetime.now(timezone.utc) - timedelta(minutes=1)).replace(tzinfo=None)
    session.add(user)
    session.commit()

    # Both header and query auth dependencies must detect expiry and demote immediately
    demoted = get_current_user_from_query(token=token, session=session)
    assert demoted.plan_name == "Free"
    assert demoted.credits == 1
    assert demoted.plan_expires_at is None
    assert demoted.brand_persona is None
