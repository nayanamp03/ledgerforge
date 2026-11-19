import getpass
from sqlalchemy import func, select
from app.database import SessionLocal
from app.models import User
from app.security import hash_password

email = input("Admin e-mail: ").strip()
password = getpass.getpass("New password (12+ characters): ")
assert len(password) >= 12, "Use at least 12 characters"

with SessionLocal.begin() as db:
    user = db.scalar(select(User).where(func.lower(User.email) == email.lower()))
    assert user, "No such user"
    user.password_hash = hash_password(password)
    user.is_active = True
print("Done. You can log in now.")
