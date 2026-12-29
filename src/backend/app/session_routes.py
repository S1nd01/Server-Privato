"""Sessioni del pannello, utenti standard e storico accessi."""
import logging
import sqlite3

from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel, Field

from . import accounts, login_history
from .auth import check_password
from .services import SERVICES

router = APIRouter()


@router.get("/api/session")
def session(request: Request):
    return _public_user(request.state.user)


@router.post("/api/session")
def login():
    try:
        login_history.daily_counts(record=True)
    except sqlite3.Error:
        logging.getLogger(__name__).warning("Storico accessi non scrivibile", exc_info=True)
    return {"ok": True}


def _public_user(user):
    return {"username": user["username"], "role": user["role"]}


class Credentials(BaseModel):
    username: str = Field(max_length=64)
    password: str = Field(min_length=1, max_length=128)


class StandardUser(Credentials):
    services: list[str] = Field(max_length=len(accounts.ASSIGNABLE))


@router.post("/api/session/login")
def login_with_password(body: Credentials, request: Request, response: Response):
    if not accounts.admin_exists():
        raise HTTPException(503, "Crea l’account admin dal terminale del server.")
    user = check_password(request, body.username, body.password)
    token = accounts.new_session(user) if user else None
    if not token:
        raise HTTPException(401, "Username o password non validi")
    accounts.logout(request.cookies.get(accounts.COOKIE))
    response.set_cookie(accounts.COOKIE, token, max_age=accounts.SESSION_SECONDS,
                        secure=True, httponly=True, samesite="strict", path="/api")
    login()
    return _public_user(user)


@router.post("/api/session/logout", status_code=204)
def logout(request: Request, response: Response):
    accounts.logout(request.cookies.get(accounts.COOKIE))
    response.delete_cookie(accounts.COOKIE, path="/api", secure=True, httponly=True, samesite="strict")


@router.get("/api/users")
def list_users():
    return {
        "users": accounts.list_standard(),
        "services": [{"id": sid, "name": SERVICES[sid]["name"]} for sid in SERVICES if sid in accounts.ASSIGNABLE],
    }


@router.post("/api/users", status_code=201)
def create_user(body: StandardUser):
    try:
        accounts.save_user(body.username, body.password, services=body.services)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    except sqlite3.IntegrityError as exc:
        raise HTTPException(409, "Username già in uso") from exc
    return {"username": accounts.normalize_username(body.username)}


@router.delete("/api/users/{username}", status_code=204)
def delete_user(username: str):
    if not accounts.delete_standard(username):
        raise HTTPException(404, "Account standard sconosciuto")


@router.get("/api/session/history")
def session_history():
    try:
        return login_history.daily_counts()
    except sqlite3.Error as exc:
        raise HTTPException(503, "Storico accessi non disponibile") from exc
