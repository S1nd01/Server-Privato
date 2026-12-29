"""Operazioni facoltative sul sistema host."""
import logging
import os
from pathlib import Path

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from .auth import check_password

router = APIRouter()


_REBOOT_REQUEST = Path("/data/panel/reboot.request")


@router.get("/api/host/reboot")
def reboot_status():
    return {"enabled": os.environ.get("PANEL_HOST_REBOOT") == "1"}


class RebootConfirmation(BaseModel):
    password: str = Field(min_length=1, max_length=128)


@router.post("/api/host/reboot", status_code=202)
def request_reboot(request: Request, body: RebootConfirmation | None = None):
    if not reboot_status()["enabled"]:
        raise HTTPException(409, "Riavvio host disabilitato")
    user = request.state.user
    if user["id"] is not None and (body is None or not check_password(request, user["username"], body.password)):
        raise HTTPException(403, "Password di conferma non valida")
    try:
        _REBOOT_REQUEST.touch(mode=0o600, exist_ok=False)
    except FileExistsError as exc:
        raise HTTPException(409, "Riavvio già richiesto") from exc
    except OSError as exc:
        raise HTTPException(503, "Impossibile registrare la richiesta di riavvio") from exc
    logging.getLogger(__name__).warning("Riavvio del server richiesto da %s", user["username"])
    return {"accepted": True}
