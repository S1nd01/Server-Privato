"""Isolated response-shape simulator. Never imports Docker or opens a live repo."""
from typing import Literal

from fastapi import Depends, HTTPException, Request
from pydantic import BaseModel

from launcher_fixture import SERVICES


class Job(BaseModel):
    kind: Literal["init", "check", "backup"]
    preserve_existing: bool = False


def mount(app, launch, require_access, events):
    running = True
    snapshots = [{"id": "11111111", "time": "2026-12-18T00:00:00Z"}]
    config = {"capable": False, "initialized": True}
    job = None

    def protect(req, op):
        launch.require_admin_operation(req, req.state.user, op)

    def service(sid, name=None):
        if sid not in SERVICES or (name is not None and name != sid + "-fixture"):
            raise HTTPException(404, "Servizio o container non disponibile")
        return {"id": sid, "name": SERVICES[sid], "description": "Servizio di prova",
                "status": "running" if running else "stopped",
                "can_stop": sid != "pihole", "containers": [
                    {"name": sid + "-fixture", "status": "running" if running else "exited"}]}

    @app.get("/api/services/{sid}", dependencies=[Depends(require_access)])
    def get_service(req: Request, sid: str):
        protect(req, "control")
        return service(sid)

    @app.get("/api/services/{sid}/containers/{name}/logs", dependencies=[Depends(require_access)])
    def logs(req: Request, sid: str, name: str, tail: int = 200):
        protect(req, "control")
        service(sid, name)
        return {"text": "info synthetic\nwarning synthetic\nerror synthetic <script>fixture</script>", "truncated": False}

    @app.post("/api/services/{sid}/{action}", dependencies=[Depends(require_access)])
    @app.post("/api/services/{sid}/containers/{name}/{action}", dependencies=[Depends(require_access)])
    def action_route(req: Request, sid: str, action: Literal["start", "stop", "restart"], name: str | None = None):
        nonlocal running
        protect(req, "control")
        record = service(sid, name)
        if action != "start" and not record["can_stop"]:
            raise HTTPException(409)
        running = action != "stop"
        events.append(("service", sid, name, action))
        return service(sid)

    @app.get("/api/modes", dependencies=[Depends(require_access)])
    def modes(req: Request):
        protect(req, "control")
        return [{"id": "risparmio", "name": "Risparmio", "description": "Ferma i servizi di prova",
                 "action": "stop", "services": ["jellyfin"]}]

    @app.post("/api/modes/{mid}/apply", dependencies=[Depends(require_access)])
    def mode(req: Request, mid: str):
        protect(req, "control")
        if mid != "risparmio":
            raise HTTPException(404)
        events.append(("mode", mid))
        return {"mode": mid, "skipped": ["optional-fixture"], "services": [service("jellyfin")]}

    @app.get("/api/backup/status", dependencies=[Depends(require_access)])
    def backup_status(req: Request):
        protect(req, "backup")
        return {"configured": True, "initialized": config["initialized"], "retention_pending": False,
                "job": job, "capabilities": {"preserve_existing": config["capable"]}}

    @app.get("/api/backup/snapshots", dependencies=[Depends(require_access)])
    def backup_snapshots(req: Request):
        protect(req, "backup")
        return snapshots

    @app.get("/api/backup/jobs/current/logs", dependencies=[Depends(require_access)])
    def backup_logs(req: Request, tail: int = 200):
        protect(req, "backup")
        return {"logs": "synthetic log backup"}

    @app.post("/api/backup/jobs", status_code=202, dependencies=[Depends(require_access)])
    def backup_start(req: Request, payload: Job):
        nonlocal job
        protect(req, "backup")
        if (payload.kind == "backup" and (not config["capable"] or not payload.preserve_existing)
                or payload.kind != "backup" and payload.preserve_existing):
            raise HTTPException(409)
        events.append(("backup", payload.kind, payload.preserve_existing))
        if payload.kind == "check":
            # The test-only simulator announces a reviewed capability after its first check.
            config["capable"] = True
        if payload.kind == "backup":
            snapshots.append({"id": "22222222", "time": "2026-12-18T01:00:00Z"})
        job = {"kind": payload.kind, "result": "ok"}
        return job
