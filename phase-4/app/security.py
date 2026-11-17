from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from fastapi import Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from jose import JWTError, jwt
from passlib.context import CryptContext
from sqlalchemy.orm import Session

from app.config import settings
from app.database import get_db
from app.models import User


ALGORITHM = "HS256"
ACCESS_TOKEN_EXPIRE_MINUTES = 30

ROLES = {"EMPLOYEE", "HR", "ACCOUNTANT", "ADMIN"}
PRIVILEGED = {"HR", "ADMIN"}
FINANCE = {"ACCOUNTANT", "ADMIN"}

password_context = CryptContext(schemes=["bcrypt"], deprecated="auto")
bearer_scheme = HTTPBearer(auto_error=False)


@dataclass(frozen=True)
class Caller:
    role: str
    employee_id: str | None = None
    user_id: str | None = None


def hash_password(password: str) -> str:
    return password_context.hash(password)


def verify_password(plain_password: str, hashed_password: str) -> bool:
    return password_context.verify(plain_password, hashed_password)


def create_access_token(user: User) -> str:
    now = datetime.now(timezone.utc)

    payload = {
        "sub": user.user_id,
        "iat": now,
        "exp": now + timedelta(minutes=ACCESS_TOKEN_EXPIRE_MINUTES),
    }

    return jwt.encode(
        payload,
        settings.secret_key,
        algorithm=ALGORITHM,
    )


def get_caller(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    db: Session = Depends(get_db),
) -> Caller:
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise HTTPException(
            status_code=401,
            detail="Authentication required",
            headers={"WWW-Authenticate": "Bearer"},
        )

    try:
        payload = jwt.decode(
            credentials.credentials,
            settings.secret_key,
            algorithms=[ALGORITHM],
        )
        user_id = payload.get("sub")

        if not user_id:
            raise HTTPException(status_code=401, detail="Invalid authentication token")

    except JWTError:
        raise HTTPException(
            status_code=401,
            detail="Invalid or expired authentication token",
            headers={"WWW-Authenticate": "Bearer"},
        )

    user = db.get(User, user_id)

    if user is None or not user.is_active:
        raise HTTPException(
            status_code=401,
            detail="User account is inactive or does not exist",
            headers={"WWW-Authenticate": "Bearer"},
        )

    if user.role not in ROLES:
        raise HTTPException(status_code=403, detail="Invalid user role")

    return Caller(
        role=user.role,
        employee_id=user.employee_id,
        user_id=user.user_id,
    )


def require_roles(*allowed_roles: str):
    allowed = set(allowed_roles)

    if not allowed or not allowed.issubset(ROLES):
        raise ValueError("Invalid or empty role configuration")

    def role_dependency(caller: Caller = Depends(get_caller)) -> Caller:
        if caller.role not in allowed:
            raise HTTPException(
                status_code=403,
                detail="Insufficient permissions",
            )
        return caller

    return role_dependency


require_hr = require_roles("HR", "ADMIN")
require_finance = require_roles("ACCOUNTANT", "ADMIN")


def ensure_owner_or_hr(caller: Caller, employee_id: str) -> None:
    if caller.role in PRIVILEGED or caller.employee_id == employee_id:
        return

    raise HTTPException(
        status_code=403,
        detail="You may only see your own payslip",
    )