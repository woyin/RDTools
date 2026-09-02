"""Auth router: login, register, current user, OAuth callbacks, MFA management."""

import json
import uuid

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.oauth_helpers import (
    exchange_code_for_token,
    fetch_user_profile,
    generate_jwt_for_user,
    match_or_create_user,
)
from app.auth.schemas import (
    LoginRequest,
    LoginResponse,
    MFASetupResponse,
    MFAStatusResponse,
    MFAVerifyRequest,
    MFAVerifyResponse,
    OAuthCallbackResponse,
    TokenResponse,
    UserCreate,
    UserResponse,
)
from app.audit_logs.service import AuditService
from app.core.config import get_settings
from app.core.database import get_db
from app.core.deps import get_current_user
from app.core.mfa import (
    create_pending_token,
    generate_mfa_secret,
    generate_qr_code_data_uri,
    get_totp_uri,
    is_mfa_available,
    verify_pending_token,
    verify_totp,
)
from app.core.password_policy import validate_password
from app.core.security import create_access_token, get_password_hash, pwd_context, verify_password
from app.models.user import User, UserKind

router = APIRouter(prefix="/auth", tags=["认证"])
settings = get_settings()

@router.post("/login", response_model=LoginResponse)
async def login(request: LoginRequest, db: AsyncSession = Depends(get_db)):
    result = await db.execute(select(User).where(User.username == request.username))
    user = result.scalar_one_or_none()

    if user is not None and user.user_kind == UserKind.agent.value:
        await AuditService.log_action(
            db,
            user_id=user.id,
            action="auth.agent_login_blocked",
            entity_type="user",
            entity_id=str(user.id),
        )
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="用户名或密码错误"
        )
    if not user or not user.hashed_password:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="用户名或密码错误"
        )
    if not verify_password(request.password, user.hashed_password):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="用户名或密码错误"
        )
    if not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN, detail="用户已被禁用"
        )

    # Check if MFA is enabled for this user
    if user.mfa_enabled and user.mfa_secret:
        # Return a pending token instead of a full access token
        pending_token = create_pending_token(str(user.id))
        return LoginResponse(
            mfa_required=True,
            pending_token=pending_token,
        )

    access_token = create_access_token(data={"sub": str(user.id), "ver": user.auth_epoch})
    return LoginResponse(access_token=access_token, must_change_password=user.must_change_password)

@router.post("/mfa/verify", response_model=MFAVerifyResponse)
async def mfa_verify(data: MFAVerifyRequest, db: AsyncSession = Depends(get_db)):
    """Verify MFA code during login flow."""
    if not data.pending_token:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="缺少 pending_token",
        )

    user_id = verify_pending_token(data.pending_token)
    if not user_id:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="MFA 验证令牌已过期，请重新登录",
        )

    try:
        uid = uuid.UUID(user_id)
    except ValueError:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="无效的用户 ID")

    result = await db.execute(select(User).where(User.id == uid))
    user = result.scalar_one_or_none()
    if not user or not user.mfa_secret:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="用户未启用 MFA"
        )

    if not verify_totp(user.mfa_secret, data.code):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="MFA 验证码错误"
        )

    access_token = create_access_token(data={"sub": str(user.id), "ver": user.auth_epoch})
    return MFAVerifyResponse(access_token=access_token)

@router.post(
    "/register", response_model=UserResponse, status_code=status.HTTP_201_CREATED
)
async def register(request: UserCreate, db: AsyncSession = Depends(get_db)):
    if not settings.auth.allow_registration:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="公开注册已关闭，请联系管理员创建账户",
        )
    # Check if username already exists
    result = await db.execute(
        select(User).where(
            (User.username == request.username) | (User.email == request.email)
        )
    )
    existing = result.scalar_one_or_none()
    if existing:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail="用户名或邮箱已存在"
        )

    # Enforce password policy
    is_valid, errors = validate_password(request.password)
    if not is_valid:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="；".join(errors),
        )

    hashed = get_password_hash(request.password)
    user = User(
        username=request.username,
        email=request.email,
        hashed_password=hashed,
        full_name=request.full_name,
        role=User.role.default.arg,
        password_history=json.dumps([hashed]),
    )
    db.add(user)
    await db.flush()
    await db.refresh(user)
    return user

@router.get("/me", response_model=UserResponse)
async def get_me(current_user: User = Depends(get_current_user)):
    return current_user

# --- MFA Management Endpoints ---

@router.get("/mfa/status", response_model=MFAStatusResponse)
async def mfa_status(current_user: User = Depends(get_current_user)):
    """Get MFA status for the current user."""
    return MFAStatusResponse(
        mfa_enabled=current_user.mfa_enabled,
        mfa_available=is_mfa_available(),
    )

@router.post("/mfa/setup", response_model=MFASetupResponse)
async def mfa_setup(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Generate a new MFA secret and QR code for setup.

    Does NOT enable MFA yet — the user must verify a code first via /mfa/enable.
    """
    if not is_mfa_available():
        raise HTTPException(
            status_code=status.HTTP_501_NOT_IMPLEMENTED,
            detail="MFA 依赖未安装 (pyotp)",
        )

    if current_user.mfa_enabled:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="MFA 已经启用，如需重新配置请先禁用",
        )

    secret = generate_mfa_secret()
    uri = get_totp_uri(secret, current_user.username)
    qr_code = generate_qr_code_data_uri(uri)

    return MFASetupResponse(
        secret=secret,
        uri=uri,
        qr_code_data_uri=qr_code,
    )

@router.post("/mfa/enable", response_model=MFAVerifyResponse)
async def mfa_enable(
    data: MFAVerifyRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Enable MFA after verifying a code from the setup secret."""
    if not data.secret:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="缺少 MFA secret，请先调用 /mfa/setup",
        )

    if current_user.mfa_enabled:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="MFA 已经启用",
        )

    if not verify_totp(data.secret, data.code):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="MFA 验证码错误，请确认认证器应用已正确配置",
        )

    # Enable MFA
    current_user.mfa_enabled = True
    current_user.mfa_secret = data.secret
    await db.flush()

    access_token = create_access_token(data={"sub": str(current_user.id), "ver": current_user.auth_epoch})
    return MFAVerifyResponse(access_token=access_token)

@router.post("/mfa/disable", response_model=TokenResponse)
async def mfa_disable(
    data: MFAVerifyRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Disable MFA. Requires current MFA code for verification."""
    if not current_user.mfa_enabled:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="MFA 未启用",
        )

    if not verify_totp(current_user.mfa_secret or "", data.code):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="MFA 验证码错误",
        )

    # Disable MFA
    current_user.mfa_enabled = False
    current_user.mfa_secret = None
    await db.flush()

    access_token = create_access_token(data={"sub": str(current_user.id), "ver": current_user.auth_epoch})
    return TokenResponse(access_token=access_token)

def _password_in_history(new_password: str, history_json: str | None) -> bool:
    if not history_json:
        return False
    try:
        history = json.loads(history_json)
    except json.JSONDecodeError:
        return False
    return any(pwd_context.verify(new_password, old_hash) for old_hash in history)


def _update_password_history(current_user: User, new_hash: str) -> None:
    try:
        history = json.loads(current_user.password_history or "[]")
    except json.JSONDecodeError:
        history = []
    history.append(new_hash)
    current_user.password_history = json.dumps(history[-5:])


@router.put("/password", response_model=TokenResponse)
async def change_password(
    current_password: str,
    new_password: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Change user password with policy enforcement and history check."""
    if not current_user.hashed_password:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="当前用户未设置密码（通过 OAuth 登录）",
        )

    if not verify_password(current_password, current_user.hashed_password):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="当前密码错误",
        )

    # Enforce password policy
    is_valid, errors = validate_password(new_password)
    if not is_valid:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="；".join(errors),
        )

    # Check password history
    if _password_in_history(new_password, current_user.password_history):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="新密码不能与最近使用过的密码相同",
        )

    # Update password
    new_hash = get_password_hash(new_password)
    current_user.hashed_password = new_hash

    # Maintain history (keep last 5)
    _update_password_history(current_user, new_hash)
    current_user.must_change_password = False
    current_user.auth_epoch += 1

    await db.flush()

    access_token = create_access_token(data={"sub": str(current_user.id), "ver": current_user.auth_epoch})
    return TokenResponse(access_token=access_token)

# --- OAuth Endpoints ---

@router.get("/microsoft/login")
async def microsoft_login():
    """Placeholder: redirect to Microsoft OAuth login."""
    tenant_id = settings.auth.microsoft.tenant_id
    client_id = settings.auth.microsoft.client_id
    redirect_uri = settings.auth.microsoft.redirect_uri
    auth_url = (
        f"https://login.microsoftonline.com/{tenant_id}/oauth2/v2.0/authorize"
        f"?client_id={client_id}"
        f"&response_type=code"
        f"&redirect_uri={redirect_uri}"
        f"&scope=openid+profile+email"
    )
    return {"auth_url": auth_url, "message": "请访问 auth_url 进行 Microsoft 登录"}

@router.get("/microsoft/callback", response_model=OAuthCallbackResponse)
async def microsoft_callback(code: str, db: AsyncSession = Depends(get_db)):
    """Handle Microsoft OAuth callback: exchange code, fetch profile, return JWT."""
    ms = settings.auth.microsoft
    try:
        token = await exchange_code_for_token(
            code=code,
            redirect_uri=ms.redirect_uri,
            token_url=(
                f"https://login.microsoftonline.com/{ms.tenant_id}"
                "/oauth2/v2.0/token"
            ),
            client_id=ms.client_id,
            client_secret=ms.client_secret,
        )
        profile = await fetch_user_profile(
            token,
            "https://graph.microsoft.com/v1.0/me",
        )
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"Microsoft OAuth 失败: {exc}",
        )

    email = profile.get("mail") or profile.get("userPrincipalName", "")
    username = profile.get("displayName", email.split("@")[0])
    if not email:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="无法获取 Microsoft 账户邮箱",
        )

    user = await match_or_create_user(db, email=email, username=username, provider="microsoft")
    jwt_token = generate_jwt_for_user(user)
    return OAuthCallbackResponse(
        access_token=jwt_token,
        user=UserResponse.model_validate(user),
    )

@router.get("/oauth/github/callback", response_model=OAuthCallbackResponse)
async def github_callback(code: str, db: AsyncSession = Depends(get_db)):
    """Handle GitHub OAuth callback."""
    github_client_id = getattr(settings.auth, "github_client_id", "")
    github_client_secret = getattr(settings.auth, "github_client_secret", "")
    if not github_client_id:
        raise HTTPException(
            status_code=status.HTTP_501_NOT_IMPLEMENTED,
            detail="GitHub OAuth 未配置",
        )
    try:
        token = await exchange_code_for_token(
            code=code,
            redirect_uri="",
            token_url="https://github.com/login/oauth/access_token",
            client_id=github_client_id,
            client_secret=github_client_secret,
        )
        profile = await fetch_user_profile(
            token,
            "https://api.github.com/user",
        )
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"GitHub OAuth 失败: {exc}",
        )

    email = profile.get("email") or f"{profile.get('login', 'user')}@github.oauth"
    username = profile.get("login", "github_user")

    user = await match_or_create_user(db, email=email, username=username, provider="github")
    jwt_token = generate_jwt_for_user(user)
    return OAuthCallbackResponse(
        access_token=jwt_token,
        user=UserResponse.model_validate(user),
    )

@router.post("/oauth/oidc/callback", response_model=OAuthCallbackResponse)
async def oidc_callback(
    code: str,
    db: AsyncSession = Depends(get_db),
):
    """Handle generic OIDC callback."""
    oidc_client_id = getattr(settings.auth, "oidc_client_id", "")
    oidc_client_secret = getattr(settings.auth, "oidc_client_secret", "")
    oidc_token_url = getattr(settings.auth, "oidc_token_url", "")
    oidc_profile_url = getattr(settings.auth, "oidc_profile_url", "")

    if not oidc_client_id or not oidc_token_url:
        raise HTTPException(
            status_code=status.HTTP_501_NOT_IMPLEMENTED,
            detail="OIDC 未配置",
        )
    try:
        token = await exchange_code_for_token(
            code=code,
            redirect_uri="",
            token_url=oidc_token_url,
            client_id=oidc_client_id,
            client_secret=oidc_client_secret,
        )
        profile = await fetch_user_profile(token, oidc_profile_url)
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"OIDC 认证失败: {exc}",
        )

    email = profile.get("email", "")
    username = profile.get("name") or profile.get("preferred_username", email.split("@")[0])
    if not email:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="无法获取 OIDC 账户邮箱",
        )

    user = await match_or_create_user(db, email=email, username=username, provider="oidc")
    jwt_token = generate_jwt_for_user(user)
    return OAuthCallbackResponse(
        access_token=jwt_token,
        user=UserResponse.model_validate(user),
    )
