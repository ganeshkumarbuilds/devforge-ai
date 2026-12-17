import hashlib
import os
import secrets
from datetime import timedelta

import bcrypt
import jwt
from fastapi import APIRouter, Depends, HTTPException, Request, Response
from psycopg.errors import UniqueViolation
from psycopg.types.json import Jsonb
from pydantic import BaseModel, Field

from .db import database, insert, now

router = APIRouter(prefix="/api/auth")


class Login(BaseModel):
    email: str = Field(
        min_length=3, max_length=254, pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$"
    )
    password: str = Field(min_length=1, max_length=256)


class Register(Login):
    name: str = Field(min_length=1, max_length=80)
    password: str = Field(min_length=8, max_length=256)


def digest(token):
    return hashlib.sha256(token.encode()).hexdigest()


def safe_user(user):
    return {key: user[key] for key in ("id", "name", "email", "settings", "createdAt")}


def user_id(request: Request):
    header = request.headers.get("authorization", "")
    try:
        if not header.startswith("Bearer "):
            raise ValueError()
        claims = jwt.decode(
            header[7:],
            os.environ["JWT_SECRET"],
            algorithms=["HS256"],
            options={"require": ["exp", "sub"]},
        )
    except (ValueError, jwt.PyJWTError):
        raise HTTPException(401, "Invalid or expired token")
    session = request.headers.get("x-session-token")
    if session or claims.get("sid"):
        hashed = digest(session) if session else claims["sid"]
        if claims.get("sid", hashed) != hashed:
            raise HTTPException(401, "Invalid session")
        with database() as conn:
            valid = conn.execute(
                """WITH active AS (
                    SELECT id, "lastSeen" FROM "Session"
                    WHERE "userId"=%s AND "tokenHash"=%s AND "revokedAt" IS NULL AND "expiresAt">now()
                ), touch AS (
                    UPDATE "Session" SET "lastSeen"=now() WHERE id IN
                    (SELECT id FROM active WHERE "lastSeen" < now() - interval '1 minute')
                ) SELECT id FROM active""",
                (claims["sub"], hashed),
            ).fetchone()
        if valid:
            request.state.session_id = valid["id"]
        if not valid:
            raise HTTPException(401, "Session expired")
    return claims["sub"]


def session(conn, user, request, response):
    token = secrets.token_hex(32)
    expires = now() + timedelta(days=7)
    hashed = digest(token)
    insert(
        conn,
        "Session",
        userId=user["id"],
        tokenHash=hashed,
        expiresAt=expires,
        ip=request.client.host if request.client else None,
        userAgent=request.headers.get("user-agent", "")[:300],
    )
    response.headers["X-Session-Token"] = token
    return {
        "user": safe_user(user),
        "sessionToken": token,
        "token": jwt.encode(
            {"sub": user["id"], "exp": expires, "sid": hashed},
            os.environ["JWT_SECRET"],
            algorithm="HS256",
        ),
    }


@router.post("/register", status_code=201)
def register(data: Register, request: Request, response: Response):
    if not data.name.strip():
        raise HTTPException(400, "Name is required")
    hashed = bcrypt.hashpw(data.password.encode()[:72], bcrypt.gensalt()).decode()
    try:
        with database() as conn:
            user = insert(
                conn,
                "User",
                name=data.name.strip(),
                email=data.email.strip().lower(),
                passwordHash=hashed,
                updatedAt=now(),
            )
            return session(conn, user, request, response)
    except UniqueViolation:
        raise HTTPException(
            409,
            {
                "error": "An account already exists with this email. Sign in to continue.",
                "details": {"field": "email"},
            },
        )


@router.post("/login")
def login(data: Login, request: Request, response: Response):
    with database() as conn:
        user = conn.execute(
            'SELECT * FROM "User" WHERE email=%s', (data.email.strip().lower(),)
        ).fetchone()
        if not user:
            raise HTTPException(
                404,
                {
                    "error": "No account found with this email.",
                    "details": {"field": "email"},
                },
            )
        if not bcrypt.checkpw(
            data.password.encode()[:72], user["passwordHash"].encode()
        ):
            raise HTTPException(
                401,
                {
                    "error": "Incorrect password. Try again.",
                    "details": {"field": "password"},
                },
            )
        return session(conn, user, request, response)


@router.get("/me")
def me(uid=Depends(user_id)):
    with database() as conn:
        user = conn.execute(
            'SELECT *, (SELECT count(*) FROM "Project" WHERE "ownerId"=%s) AS "projectCount", (SELECT count(*) FROM "Session" WHERE "userId"=%s AND "expiresAt">now() AND "revokedAt" IS NULL) AS "sessionCount" FROM "User" WHERE id=%s',
            (uid, uid, uid),
        ).fetchone()
        if not user:
            raise HTTPException(401, "User no longer exists")
        return {
            "user": {
                **safe_user(user),
                "projectCount": user["projectCount"],
                "sessionCount": user["sessionCount"],
            }
        }


@router.patch("/profile")
def profile(data: dict, uid=Depends(user_id)):
    name = str(data.get("name", "")).strip()
    if not 0 < len(name) <= 80:
        raise HTTPException(400, "Name must contain 1 to 80 characters")
    with database() as conn:
        user = conn.execute(
            'UPDATE "User" SET name=%s,"updatedAt"=now() WHERE id=%s RETURNING *',
            (name, uid),
        ).fetchone()
        if not user:
            raise HTTPException(401, "User no longer exists")
        return {"user": safe_user(user)}


@router.patch("/settings")
def settings(data: dict, uid=Depends(user_id)):
    payload = data.get("settings", data)
    if not isinstance(payload, dict):
        raise HTTPException(400, "Settings must be a JSON object")
    with database() as conn:
        row = conn.execute(
            """UPDATE "User" SET settings=coalesce(settings,'{}'::jsonb) || %s,"updatedAt"=now() WHERE id=%s RETURNING settings""",
            (Jsonb(payload), uid),
        ).fetchone()
        if not row:
            raise HTTPException(401, "User no longer exists")
        return row


@router.get("/sessions")
def sessions(request: Request, uid=Depends(user_id)):
    with database() as conn:
        return {
            "currentId": getattr(request.state, "session_id", None),
            "sessions": conn.execute(
                'SELECT id,ip,"userAgent","createdAt","lastSeen","expiresAt","revokedAt" FROM "Session" WHERE "userId"=%s AND "expiresAt">now() AND "revokedAt" IS NULL ORDER BY "lastSeen" DESC LIMIT 20',
                (uid,),
            ).fetchall()
        }


@router.delete("/sessions/{sid}")
def revoke_session(sid: str, uid=Depends(user_id)):
    with database() as conn:
        row = conn.execute(
            'UPDATE "Session" SET "revokedAt"=now() WHERE id=%s AND "userId"=%s AND "revokedAt" IS NULL RETURNING id,"revokedAt"',
            (sid, uid),
        ).fetchone()
        if not row:
            raise HTTPException(404, "Active session not found")
    return {"ok": True, "session": row}


@router.post("/logout")
def logout(request: Request):
    token = request.headers.get("x-session-token")
    if token:
        with database() as conn:
            conn.execute(
                'UPDATE "Session" SET "revokedAt"=now() WHERE "tokenHash"=%s',
                (digest(token),),
            )
    return {"ok": True}


@router.post("/change-password")
def password(data: dict, uid=Depends(user_id)):
    new = data.get("newPassword", "")
    if not isinstance(new, str) or not 8 <= len(new) <= 256:
        raise HTTPException(400, "New password must contain 8 to 256 characters")
    with database() as conn:
        user = conn.execute(
            'SELECT "passwordHash" FROM "User" WHERE id=%s FOR UPDATE', (uid,)
        ).fetchone()
        if not bcrypt.checkpw(
            str(data.get("currentPassword", "")).encode()[:72],
            user["passwordHash"].encode(),
        ):
            raise HTTPException(400, "Current password is incorrect")
        conn.execute(
            'UPDATE "User" SET "passwordHash"=%s,"updatedAt"=now() WHERE id=%s',
            (bcrypt.hashpw(new.encode()[:72], bcrypt.gensalt()).decode(), uid),
        )
        conn.execute('UPDATE "Session" SET "revokedAt"=now() WHERE "userId"=%s', (uid,))
    return {"ok": True}
