"""用户认证路由：注册 / 登录 / 当前用户。"""

from __future__ import annotations

from fastapi import APIRouter, Depends, Header, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.security import create_token, hash_password, parse_token, verify_password
from app.models.entities import User

router = APIRouter(prefix="/api/auth", tags=["认证"])


class RegisterRequest(BaseModel):
    username: str = Field(min_length=2, max_length=50, description="登录名")
    password: str = Field(min_length=6, max_length=64, description="密码，至少 6 位")
    real_name: str | None = Field(default=None, max_length=50, description="真实姓名（选填）")


class LoginRequest(BaseModel):
    username: str = Field(min_length=1, max_length=50)
    password: str = Field(min_length=1, max_length=64)


def current_user(
    authorization: str | None = Header(default=None),
    db: Session = Depends(get_db),
) -> User:
    """从 Authorization: Bearer <token> 解析当前用户（依赖注入用）。"""
    if not authorization or not authorization.lower().startswith("bearer "):
        raise HTTPException(status_code=401, detail="未登录")
    uid = parse_token(authorization[7:].strip())
    if uid is None:
        raise HTTPException(status_code=401, detail="登录已过期，请重新登录")
    user = db.get(User, uid)
    if user is None or user.status != 1:
        raise HTTPException(status_code=401, detail="账号不存在或已被禁用")
    return user


def get_optional_user(
    authorization: str | None = Header(default=None),
    db: Session = Depends(get_db),
) -> User | None:
    """可选认证：带合法 token 返回用户，否则返回 None（不报错）。"""
    if not authorization or not authorization.lower().startswith("bearer "):
        return None
    uid = parse_token(authorization[7:].strip())
    if uid is None:
        return None
    user = db.get(User, uid)
    return user if user is not None and user.status == 1 else None


def _user_out(u: User) -> dict:
    return {"id": u.id, "username": u.username, "real_name": u.real_name, "role": u.role}


@router.post("/register")
def register(payload: RegisterRequest, db: Session = Depends(get_db)) -> dict:
    """注册新用户。"""
    exists = db.query(User).filter(User.username == payload.username).first()
    if exists:
        raise HTTPException(status_code=400, detail="用户名已被注册")
    user = User(
        username=payload.username,
        password_hash=hash_password(payload.password),
        real_name=payload.real_name,
        role="student",
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    return {"code": 0, "message": "注册成功", "user": _user_out(user), "token": create_token(user.id)}


@router.post("/login")
def login(payload: LoginRequest, db: Session = Depends(get_db)) -> dict:
    """登录，返回 token 与用户信息。"""
    user = db.query(User).filter(User.username == payload.username).first()
    if user is None or not verify_password(payload.password, user.password_hash):
        raise HTTPException(status_code=401, detail="用户名或密码错误")
    if user.status != 1:
        raise HTTPException(status_code=403, detail="账号已被禁用")
    return {"code": 0, "message": "登录成功", "user": _user_out(user), "token": create_token(user.id)}


@router.get("/me")
def me(user: User = Depends(current_user)) -> dict:
    """获取当前登录用户信息（用于校验 token）。"""
    return {"code": 0, "user": _user_out(user)}
