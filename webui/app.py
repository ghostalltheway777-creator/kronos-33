"""
Kronos WebUI — FastAPI backend med WebSocket for real-time agent status.
Kør via desktop.py (PyWebView) eller direkte med uvicorn.
"""
import asyncio
import json
import os
import subprocess
import sys
import time
from pathlib import Path
from typing import Optional

import uvicorn
from fastapi import FastAPI, WebSocket, WebSocketDisconnect, UploadFile, File, Form, Header, HTTPException, Depends
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse
from pydantic import BaseModel

# Sørg for at kronos-pakken er tilgængelig
sys.path.insert(0, str(Path(__file__).parent.parent))

from kronos.pool import AGENTS, CLI_AGENTS, TIER1, TIER2, TIER3
from kronos.planner import plan
from kronos.router import route, agents_for_role
from kronos.memory import new_session, store, summary as mem_summary
from kronos import gbrain
from kronos.agent_loop import run_loop
from kronos.project import get_or_create, list_projects, delete_project
from kronos import auth

app = FastAPI(title="Kronos Command Center", docs_url=None, redoc_url=None)

# ── Static files ──────────────────────────────────────────────────────────────
STATIC = Path(__file__).parent / "static"
app.mount("/static", StaticFiles(directory=str(STATIC)), name="static")

@app.get("/")
async def root():
    return FileResponse(str(STATIC / "index.html"))

@app.get("/sw.js")
async def sw():
    # Serveres fra roden så service worker-scope dækker hele appen
    return FileResponse(str(STATIC / "sw.js"), media_type="application/javascript")


# ── Auth ──────────────────────────────────────────────────────────────────────
def require_auth(authorization: str = Header(default="")):
    token = authorization.removeprefix("Bearer ").strip()
    user = auth.check_token(token)
    if not user:
        raise HTTPException(status_code=401, detail="Ikke logget ind")
    return user

def require_admin(user: dict = Depends(require_auth)):
    if user["role"] != "admin":
        raise HTTPException(status_code=403, detail="Kræver admin")
    return user

class AuthReq(BaseModel):
    username: str
    password: str

class ApproveReq(BaseModel):
    username: str
    approve: bool

@app.get("/api/auth/state")
async def api_auth_state():
    return {"has_users": auth.has_users()}

@app.post("/api/auth/register")
async def api_register(req: AuthReq):
    r = auth.register(req.username, req.password)
    if r.get("ok") and not r.get("approved"):
        await emit({"type": "user_pending", "username": req.username.strip().lower()})
    return r

@app.post("/api/auth/login")
async def api_login(req: AuthReq):
    return auth.login(req.username, req.password)

@app.post("/api/auth/logout")
async def api_logout(authorization: str = Header(default="")):
    auth.logout(authorization.removeprefix("Bearer ").strip())
    return {"ok": True}

@app.get("/api/auth/me")
async def api_me(user: dict = Depends(require_auth)):
    return user

@app.get("/api/auth/pending")
async def api_pending(user: dict = Depends(require_admin)):
    return {"pending": auth.pending_users()}

@app.post("/api/auth/approve")
async def api_approve(req: ApproveReq, user: dict = Depends(require_admin)):
    return auth.approve_user(req.username, req.approve)


class ModeReq(BaseModel):
    mode: str

@app.get("/api/settings/mode")
async def api_get_mode(user: dict = Depends(require_auth)):
    from kronos import settings
    return {"mode": settings.get_mode()}

@app.post("/api/settings/mode")
async def api_set_mode(req: ModeReq, user: dict = Depends(require_auth)):
    from kronos import settings
    return settings.set_mode(req.mode)


# ── WebSocket broadcast manager ───────────────────────────────────────────────
class WSManager:
    def __init__(self):
        self._clients: list[WebSocket] = []

    async def connect(self, ws: WebSocket):
        await ws.accept()
        self._clients.append(ws)

    def disconnect(self, ws: WebSocket):
        if ws in self._clients:
            self._clients.remove(ws)

    async def broadcast(self, data: dict):
        dead = []
        msg = json.dumps(data, ensure_ascii=False)
        for ws in self._clients:
            try:
                await ws.send_text(msg)
            except Exception:
                dead.append(ws)
        for ws in dead:
            self.disconnect(ws)


mgr = WSManager()


# ── Agent state ───────────────────────────────────────────────────────────────
agent_states: dict[str, dict] = {}
_tier_map = {
    **{a.name: "T1" for a in TIER1},
    **{a.name: "T2" for a in TIER2},
    **{a.name: "T3" for a in TIER3},
}

def _init_agent_states():
    for a in AGENTS:
        agent_states[a.name] = {
            "name": a.name,
            "model": a.model,
            "role": a.role,
            "tier": _tier_map.get(a.name, "T3"),
            "provider": _extract_provider(a),
            "limit": str(a.daily_limit) if a.daily_limit else "ubegr.",
            "status": "idle",
            "task": "",
            "available": a.available,
            "availability_reason": a.availability_reason,
            "api_key_env": a.api_key_env,
        }
    for a in CLI_AGENTS:
        agent_states[a.name] = {
            "name": a.name,
            "model": "CLI",
            "role": a.role,
            "tier": "T1",
            "provider": "Lokal",
            "limit": str(a.daily_limit) if a.daily_limit else "ubegr.",
            "status": "idle",
            "task": "",
            "available": a.available,
            "enabled": a.enabled,
            "in_flight": a._in_flight,
            "requests_today": a._requests_today,
        }

def _extract_provider(agent) -> str:
    # Brug _base_url (string) frem for agent._client.base_url — sidstnævnte ville
    # tvinge den lazy klient oprettet for ALLE 37 agenter ved import (~32s) og
    # forsinke serverens opstart så desktop.py's _wait timer ud.
    from urllib.parse import urlparse
    host = urlparse(agent._base_url).hostname or ""
    providers = {
        "integrate.api.nvidia.com": "NVIDIA NIM",
        "generativelanguage.googleapis.com": "Google",
        "api.groq.com": "Groq",
        "api.mistral.ai": "Mistral",
        "openrouter.ai": "OpenRouter",
        "api.cerebras.ai": "Cerebras",
        "models.inference.ai.azure.com": "GitHub",
        "api.cohere.ai": "Cohere",
        "api-inference.huggingface.co": "HuggingFace",
        "api.sambanova.ai": "SambaNova",
    }
    return next((v for k, v in providers.items() if k in host), "Unknown")

_init_agent_states()


def _agents_payload() -> list[dict]:
    """Agent-tilstande med friskt kvote-forbrug og tilgængelighed."""
    from kronos.pool import get_agent
    for st in agent_states.values():
        a = get_agent(st["name"])
        if a:
            st["used"] = getattr(a, "_requests_today", 0)
            st["available"] = a.available
            st["availability_reason"] = a.availability_reason
    return list(agent_states.values())


# ── Global stats + task history (persisteret på tværs af genstarter) ─────────
STATE_FILE = Path(__file__).parent.parent / "state.json"

stats = {
    "tasks_completed": 0,
    "tasks_failed": 0,
    "agents_active": 0,
    "subtasks_total": 0,
    "uptime_start": time.time(),
}
task_history: list[dict] = []
task_running = False

def _load_state():
    if STATE_FILE.exists():
        try:
            data = json.loads(STATE_FILE.read_text(encoding="utf-8"))
            stats["tasks_completed"] = data.get("tasks_completed", 0)
            stats["tasks_failed"] = data.get("tasks_failed", 0)
            stats["subtasks_total"] = data.get("subtasks_total", 0)
            task_history.extend(data.get("task_history", [])[-100:])
        except Exception:
            pass

def _save_state():
    try:
        STATE_FILE.write_text(json.dumps({
            "tasks_completed": stats["tasks_completed"],
            "tasks_failed": stats["tasks_failed"],
            "subtasks_total": stats["subtasks_total"],
            "task_history": task_history[-100:],
        }, ensure_ascii=False), encoding="utf-8")
    except Exception:
        pass

_load_state()

# ── Task queue ────────────────────────────────────────────────────────────────
_task_queue: asyncio.Queue = asyncio.Queue()
_queue_items: list[dict] = []   # [{task, files}] — hvad der venter

# ── Planlagte opgaver ─────────────────────────────────────────────────────────
SCHEDULES_FILE = Path(__file__).parent.parent / "schedules.json"

def _load_schedules() -> list[dict]:
    if SCHEDULES_FILE.exists():
        try:
            return json.loads(SCHEDULES_FILE.read_text(encoding="utf-8"))
        except Exception:
            return []
    return []

def _save_schedules(schedules: list[dict]):
    SCHEDULES_FILE.write_text(json.dumps(schedules, ensure_ascii=False, indent=2), encoding="utf-8")

async def _schedule_worker():
    """Tjekker hvert 30. sekund om en planlagt opgave skal køre (én gang dagligt)."""
    while True:
        try:
            now = time.localtime()
            hhmm = f"{now.tm_hour:02d}:{now.tm_min:02d}"
            today = f"{now.tm_year}-{now.tm_mon:02d}-{now.tm_mday:02d}"
            schedules = _load_schedules()
            changed = False
            for s in schedules:
                if s.get("enabled", True) and s.get("time") == hhmm and s.get("last_run") != today:
                    s["last_run"] = today
                    changed = True
                    await log(f"Planlagt opgave starter: {s['task'][:60]}", "task")
                    await _enqueue(s["task"], [], s.get("level", 1), s.get("project_name", ""))
            if changed:
                _save_schedules(schedules)
        except Exception:
            pass
        await asyncio.sleep(30)


# ── Helper: emit events ───────────────────────────────────────────────────────
# Event-replay: mobilen mister WebSocket når skærmen låses — ved reconnect
# afspilles de seneste events så UI'et genskaber tilstanden. Opgaven selv
# kører altid videre på serveren uanset om klienten er forbundet.
REPLAY_TYPES = {"log", "task_start", "task_plan", "subtask_start", "subtask_done",
                "tool_action", "task_complete", "task_error", "project_open", "status"}
_event_log: list[dict] = []
_seq = 0

async def emit(event: dict):
    global _seq
    if event.get("type") in REPLAY_TYPES:
        _seq += 1
        event["_seq"] = _seq
        _event_log.append(event)
        if len(_event_log) > 300:
            del _event_log[:100]
    await mgr.broadcast(event)

async def set_agent(name: str, status: str, task: str = ""):
    if name in agent_states:
        agent_states[name]["status"] = status
        agent_states[name]["task"] = task
    stats["agents_active"] = sum(1 for s in agent_states.values() if s["status"] == "working")
    await emit({"type": "agent_update", "agent": name, "status": status, "task": task, "active_count": stats["agents_active"]})

async def log(msg: str, level: str = "info"):
    await emit({"type": "log", "msg": msg, "level": level})

async def _emit_queue():
    await emit({"type": "queue_update", "queue": [i["task"][:80] for i in _queue_items], "size": len(_queue_items)})

async def _queue_worker():
    while True:
        item = await _task_queue.get()
        if _queue_items:
            _queue_items.pop(0)
        await _emit_queue()
        try:
            await _run_task(item["task"], item["files"], item.get("level", 1),
                            item.get("project_name", ""),
                            preplanned=item.get("preplanned"),
                            done_results=item.get("done_results"),
                            auto=item.get("auto", False))
        finally:
            _task_queue.task_done()


# ── WebSocket endpoint ────────────────────────────────────────────────────────
@app.websocket("/ws")
async def ws_endpoint(ws: WebSocket):
    # Auth via query param — browsere kan ikke sætte headers på WebSockets
    user = auth.check_token(ws.query_params.get("token", ""))
    if not user:
        await ws.close(code=4401)
        return
    await mgr.connect(ws)
    # Gemt, uafsluttet plan — så et forbindelsestab/genstart ikke ser tomt ud;
    # brugeren kan se planen igen og fortsætte hvor den slap.
    from kronos import planstore
    saved_plan = planstore.load_active()
    # Send full initial state on connect
    await ws.send_text(json.dumps({
        "type": "init",
        "agents": _agents_payload(),
        "stats": stats,
        "history": task_history[-10:],
        "gbrain_ready": gbrain.is_ready(),
        "queue": [i["task"][:80] for i in _queue_items],
        "queue_size": len(_queue_items),
        "running": task_running,
        "replay": _event_log,
        "saved_plan": saved_plan,
    }, ensure_ascii=False))
    try:
        while True:
            await ws.receive_text()
    except WebSocketDisconnect:
        mgr.disconnect(ws)


# ── REST endpoints ────────────────────────────────────────────────────────────
class TaskReq(BaseModel):
    task: str
    files: list[str] = []
    level: int = 1          # 1=forslag, 2=sandbox, 3=fuld
    project_name: str = ""  # bruges ved level 2+
    auto: bool = False      # Auto-projekt: kør hele planen til den ER færdig+verificeret

@app.get("/api/projects")
async def api_projects(user: dict = Depends(require_auth)):
    return {"projects": list_projects()}


@app.delete("/api/project/{name}")
async def api_delete_project(name: str, user: dict = Depends(require_auth)):
    ok = await asyncio.to_thread(delete_project, name)
    if not ok:
        return {"ok": False, "error": "Projekt findes ikke"}
    return {"ok": True}


# ── Git-checkpoints: se historik og fortryd ───────────────────────────────────
def _git_run(project_dir, *args):
    return subprocess.run(["git", "-C", str(project_dir), *args],
                          capture_output=True, text=True, timeout=30,
                          encoding="utf-8", errors="replace")

@app.get("/api/project/{name}/checkpoints")
async def api_checkpoints(name: str, user: dict = Depends(require_auth)):
    d = get_or_create(name)
    r = await asyncio.to_thread(_git_run, d, "log", "--oneline", "-20")
    lines = [l for l in r.stdout.splitlines() if l.strip()]
    return {"checkpoints": lines}

@app.post("/api/project/{name}/rollback")
async def api_rollback(name: str, user: dict = Depends(require_auth)):
    """Fortryd seneste checkpoint — ruller projektet ét commit tilbage."""
    d = get_or_create(name)
    log_r = await asyncio.to_thread(_git_run, d, "log", "--oneline", "-2")
    if len([l for l in log_r.stdout.splitlines() if l.strip()]) < 2:
        return {"ok": False, "error": "Intet ældre checkpoint at rulle tilbage til"}
    r = await asyncio.to_thread(_git_run, d, "reset", "--hard", "HEAD~1")
    if r.returncode != 0:
        return {"ok": False, "error": r.stderr[:200]}
    head = await asyncio.to_thread(_git_run, d, "log", "--oneline", "-1")
    await log(f"⏪ {name}: rullede tilbage til {head.stdout.strip()}", "warn")
    return {"ok": True, "now_at": head.stdout.strip()}

async def _enqueue(task: str, files: list[str] = None, level: int = 1, project_name: str = "",
                   preplanned: list = None, done_results: dict = None, auto: bool = False):
    item = {"task": task, "files": files or [], "level": level, "project_name": project_name,
            "preplanned": preplanned, "done_results": done_results, "auto": auto}
    _queue_items.append(item)
    pos = len(_queue_items)
    await _task_queue.put(item)
    await _emit_queue()
    return pos

@app.post("/api/task")
async def api_task(req: TaskReq, user: dict = Depends(require_auth)):
    # Auto-projekt kræver mindst sandbox-niveau (skal kunne skrive/køre filer)
    lvl = max(req.level, 2) if req.auto else req.level
    pos = await _enqueue(req.task, req.files, lvl, req.project_name, auto=req.auto)
    return {"status": "queued", "position": pos, "level": lvl, "auto": req.auto}


async def _run_orchestra_job(goal: str):
    """Kør Chef+Underchef-orchestra med ægte eksekvering. Streamer udelukkende
    via log() til feed'et — rører bevidst IKKE task_start/task_done-lifecyclen,
    så den eksisterende UI-state-maskine ikke kan brydes."""
    global task_running
    from kronos import orchestra
    task_running = True
    EMO = {"architects": "🏛️", "builders": "🔨", "testers": "🧪",
           "researchers": "🔭", "fast_strike": "⚡"}
    try:
        await log(f"👔 Chef+Underchef starter: {goal[:80]}", "task")

        async def oemit(kind, data):
            if kind == "plan":
                await log(f"👔 Chefen uddelte {len(data)} opgaver til teams", "task")
                for it in data:
                    e = EMO.get(it["team"], "•")
                    await log(f"  [{it['id']}] {e} {it['team']}: {it['task'][:70]}", "agent")
            elif kind == "dedup":
                await log(f"🧹 Ledger fjernede {len(data)} dobbeltopgave(r)", "info")
            elif kind == "round":
                await log(f"▶ Runde {data['round']} — kører {len(data['ran'])} opgave(r)", "task")
            elif kind == "exec":
                ok = data["passed"]
                tests = " (pytest: pass)" if data.get("tests_passed") else (" (pytest: fail)" if data.get("tests_ran") else "")
                await log(f"⚙ Ægte kørsel: {'✓ grøn' if ok else '✗ fejlede'}{tests}", "info" if ok else "warn")
            elif kind == "escalate":
                await log(f"⤴ Selv-heling: opgave [{data['id']}] eskaleret til {EMO.get(data['to_team'],'')} "
                          f"{data['to_team']} (rolle {data['to_role']})", "warn")
            elif kind == "verdicts":
                for tid, v in data.items():
                    await log(f"  Underchef [{tid}]: {'✓ godkendt' if v['status']=='accept' else '↻ lav om'}", "agent")
            elif kind == "done":
                gt = data.get("execution_passed")
                tail = "" if gt is None else (" · kørsel grøn ✓" if gt else " · kørsel ikke grøn ✗")
                await log(f"🏁 Færdig: {data['accepted']}/{data['total']} godkendt på {data['rounds']} runde(r){tail}", "task")

        report = await orchestra.run(goal, emit=oemit)
        ex = report.get("execution", {})
        if ex.get("sandbox"):
            await log(f"📂 Kode i sandbox: {ex['sandbox']}", "info")
    except Exception as e:
        await log(f"Orchestra fejlede: {e}", "warn")
    finally:
        task_running = False

@app.post("/api/orchestra")
async def api_orchestra(req: TaskReq, user: dict = Depends(require_auth)):
    """Start Chef+Underchef-orchestra (teams, op til 25 agenter, ægte kørsel).
    Følg med i feed'et. Kører ikke gennem opgave-køen."""
    if task_running:
        return {"status": "optaget", "error": "En opgave kører allerede"}
    if not (req.task or "").strip():
        return {"status": "tom", "error": "Skriv et mål først"}
    asyncio.create_task(_run_orchestra_job(req.task))
    return {"status": "startet"}


@app.get("/api/org")
async def api_org(user: dict = Depends(require_auth)):
    """Org-chart: 3 divisioner (chef/underchef/opfølger + subteams)."""
    from kronos import divisions
    return divisions.summary()


async def _run_company_job(goal: str):
    """Kør HOVED-CHEFEN (CEO): splitter målet i op til 3 delprojekter og kører
    en orchestra pr. division PARALLELT. Streamer udelukkende via log()."""
    global task_running
    from kronos import company
    task_running = True
    EMO = {"alpha": "🟥", "bravo": "🟩", "charlie": "🟦"}
    try:
        await log(f"🎩 Hoved-chef starter: {goal[:80]}", "task")

        async def cemit(kind, data):
            if kind == "projects":
                await log(f"🎩 Hoved-chefen splittede målet i {len(data)} delprojekt(er)", "task")
                for i, p in enumerate(data):
                    await log(f"  [{i+1}] {p[:80]}", "agent")
            elif kind == "project_start":
                e = EMO.get(data["division"], "•")
                await log(f"{e} {data['name']} starter: {data['project'][:70]}", "task")
            elif kind == "division":
                e = EMO.get(data["division"], "•")
                d = data["data"]
                if data["kind"] == "exec":
                    ok = d["passed"]
                    tests = " (pytest: pass)" if d.get("tests_passed") else (" (pytest: fail)" if d.get("tests_ran") else "")
                    await log(f"{e} ⚙ Ægte kørsel: {'✓ grøn' if ok else '✗ fejlede'}{tests}", "info" if ok else "warn")
                elif data["kind"] == "round":
                    await log(f"{e} ▶ Runde {d['round']} — {len(d['ran'])} opgave(r)", "agent")
            elif kind == "project_done":
                e = EMO.get(data["division"], "•")
                gt = data.get("execution_passed")
                tail = "" if gt is None else (" · kørsel grøn ✓" if gt else " · kørsel ikke grøn ✗")
                await log(f"{e} {data['name']} færdig: {data['accepted']}/{data['total']} godkendt{tail}", "task")
            elif kind == "ceo_done":
                await log(f"🏁 Hoved-chef færdig: {data['accepted']}/{data['total']} opgaver godkendt "
                          f"på tværs af {data['projects']} delprojekt(er) — "
                          f"{'alt kører ✓' if data['all_ok'] else 'noget kører ikke endnu ✗'}", "task")

        await company.run(goal, emit=cemit)
    except Exception as e:
        await log(f"Hoved-chef fejlede: {e}", "warn")
    finally:
        task_running = False


@app.post("/api/company")
async def api_company(req: TaskReq, user: dict = Depends(require_auth)):
    """Start HOVED-CHEFEN (CEO): splitter målet i op til 3 delprojekter og kører
    3 divisioner (hver med egen chef+underchef+opfølger) PARALLELT."""
    if task_running:
        return {"status": "optaget", "error": "En opgave kører allerede"}
    if not (req.task or "").strip():
        return {"status": "tom", "error": "Skriv et mål først"}
    asyncio.create_task(_run_company_job(req.task))
    return {"status": "startet"}

@app.post("/api/plan/clear")
async def api_plan_clear(user: dict = Depends(require_auth)):
    """Forkast den gemte plan."""
    from kronos import planstore
    planstore.clear()
    return {"status": "ryddet"}

@app.get("/api/plan/active")
async def api_plan_active(user: dict = Depends(require_auth)):
    """Den gemte, uafsluttede plan (hvis nogen) — så UI'en kan tilbyde 'Fortsæt'."""
    from kronos import planstore
    return {"plan": planstore.load_active()}

@app.post("/api/plan/resume")
async def api_plan_resume(user: dict = Depends(require_auth)):
    """Genoptag den gemte plan: kør kun de subtasks der ikke blev færdige,
    med de færdiges output som kontekst. Planlægning springes helt over."""
    from kronos import planstore
    from kronos.planner import Subtask
    data = planstore.load_active()
    if not data:
        return {"status": "ingen_plan"}
    if task_running:
        return {"status": "optaget", "error": "En opgave kører allerede"}
    done_results = {s["id"]: s.get("content", "") for s in data["subtasks"] if s["status"] == "done"}
    remaining = [
        Subtask(s["id"], s["task"], s["role"], s["depends_on"])
        for s in data["subtasks"] if s["status"] != "done"
    ]
    if not remaining:
        planstore.mark_complete()
        return {"status": "allerede_faerdig"}
    pos = await _enqueue(data["task"], [], data.get("level", 1), data.get("project", ""),
                         preplanned=remaining, done_results=done_results)
    return {"status": "genoptager", "position": pos,
            "remaining": len(remaining), "done": len(done_results)}

@app.post("/api/task/upload")
async def api_task_upload(task: str = Form(...), files: list[UploadFile] = File(default=[]),
                          level: int = Form(default=1), project_name: str = Form(default=""),
                          user: dict = Depends(require_auth)):
    tmp_paths = []
    tmp_dir = Path(os.environ.get("TEMP", "/tmp")) / "kronos_uploads"
    tmp_dir.mkdir(exist_ok=True)
    for f in files:
        tmp = tmp_dir / f.filename
        tmp.write_bytes(await f.read())
        tmp_paths.append(str(tmp))
    pos = await _enqueue(task, tmp_paths, level, project_name)
    return {"status": "queued", "position": pos, "files": len(tmp_paths)}

@app.get("/api/queue")
async def api_queue(user: dict = Depends(require_auth)):
    return {"queue": [i["task"][:80] for i in _queue_items], "size": len(_queue_items)}

@app.get("/api/agents")
async def api_agents(user: dict = Depends(require_auth)):
    return {"agents": _agents_payload()}

@app.get("/api/health")
async def api_health(user: dict = Depends(require_auth)):
    """Live sundhed pr. agent: state (ready/cooldown/dead), pålidelighed, latency.
    Grundlag for et dashboard der viser hvilke agenter der er hurtigst/mest stabile."""
    from kronos import health
    rows = health.summary()
    ready = [r for r in rows if r["state"] == "ready"]
    fastest = sorted([r for r in ready if r["latency"]], key=lambda r: r["latency"])[:5]
    return {
        "agents": rows,
        "ready": len(ready),
        "dead": [r["name"] for r in rows if r["state"] == "dead"],
        "cooldown": [r["name"] for r in rows if r["state"] == "cooldown"],
        "fastest": [{"name": r["name"], "latency": r["latency"]} for r in fastest],
        "total": len(rows),
    }

@app.post("/api/cli-toggle")
async def api_cli_toggle(req: dict, user: dict = Depends(require_auth)):
    """Slå en CLI-agent (claude-code / codex) til eller fra uden genstart."""
    name = (req.get("name") or "").strip()
    enabled = bool(req.get("enabled", True))
    agent = next((a for a in CLI_AGENTS if a.name == name), None)
    if not agent:
        from fastapi import HTTPException
        raise HTTPException(404, f"CLI-agent '{name}' ikke fundet")
    agent.enabled = enabled
    return {"name": name, "enabled": agent.enabled, "available": agent.available}

@app.get("/api/learning")
async def api_learning(user: dict = Depends(require_auth)):
    """Hvad KRONOS har lært: pr. rolle, hvilke agenter der klarer den bedst
    (succesrate + latency), baseret på faktisk erfaring fra tidligere opgaver."""
    from kronos import learning
    data = learning.summary()
    best = {}
    for role, agents in data.items():
        ranked = sorted(
            agents.items(),
            key=lambda kv: -((kv[1]["ok"] + 1) / (kv[1]["ok"] + kv[1]["fail"] + 2)),
        )
        best[role] = [
            {"agent": n, "ok": s["ok"], "fail": s["fail"],
             "rate": round((s["ok"] + 1) / (s["ok"] + s["fail"] + 2), 2),
             "latency": round(s.get("latency", 0), 2)}
            for n, s in ranked[:5]
        ]
    return {"best_per_role": best, "roles_learned": len(data)}

@app.post("/api/health/recheck")
async def api_health_recheck(user: dict = Depends(require_auth)):
    """Kør sundhedstjekket igen manuelt — fx efter at have rettet en API-nøgle."""
    from kronos import health
    res = await health.check_all(log=log)
    return res

@app.get("/api/stats")
async def api_stats(user: dict = Depends(require_auth)):
    return {**stats, "uptime_seconds": time.time() - stats["uptime_start"]}

@app.get("/api/memory/status")
async def api_memory(user: dict = Depends(require_auth)):
    return {
        "gbrain_ready": gbrain.is_ready(),
        "gbrain_dir": str(gbrain.GBRAIN_DIR),
        "has_zero_entropy": bool(os.environ.get("ZEROENTROPY_API_KEY")),
    }

# ── Push-notifikationer ───────────────────────────────────────────────────────
from kronos import push as push_mod

@app.get("/api/push/vapid")
async def api_push_vapid(user: dict = Depends(require_auth)):
    return {"key": push_mod.public_key()}

@app.post("/api/push/subscribe")
async def api_push_subscribe(sub: dict, user: dict = Depends(require_auth)):
    push_mod.subscribe(sub)
    return {"ok": True}

def _push_async(title: str, body: str):
    """Send push i baggrundstråd — blokerer ikke event-loopet."""
    import threading
    threading.Thread(target=push_mod.send_all, args=(title, body), daemon=True).start()


class ScheduleReq(BaseModel):
    time: str               # "08:00"
    task: str
    level: int = 1
    project_name: str = ""

@app.get("/api/schedules")
async def api_schedules(user: dict = Depends(require_auth)):
    return {"schedules": _load_schedules()}

@app.post("/api/schedules")
async def api_schedule_add(req: ScheduleReq, user: dict = Depends(require_auth)):
    schedules = _load_schedules()
    sid = max((s.get("id", 0) for s in schedules), default=0) + 1
    schedules.append({"id": sid, "time": req.time, "task": req.task,
                      "level": req.level, "project_name": req.project_name,
                      "enabled": True, "last_run": ""})
    _save_schedules(schedules)
    return {"ok": True, "id": sid}

@app.delete("/api/schedules/{sid}")
async def api_schedule_del(sid: int, user: dict = Depends(require_auth)):
    schedules = [s for s in _load_schedules() if s.get("id") != sid]
    _save_schedules(schedules)
    return {"ok": True}

@app.get("/api/network")
async def api_network(user: dict = Depends(require_auth)):
    import socket
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        ip = s.getsockname()[0]
        s.close()
    except Exception:
        ip = "127.0.0.1"
    port = int(os.environ.get("KRONOS_PORT", "7890"))
    return {"ip": ip, "port": port, "url": f"http://{ip}:{port}"}


# ── Task execution engine ─────────────────────────────────────────────────────
AGENT_SYSTEM = (
    "Du er en specialist-agent i Kronos multi-agent systemet. "
    "Udfør opgaven præcist og autonomt — ingen bekræftelse, kun output.\n\n"
    "KVALITETSREGLER (vigtigst):\n"
    "- Tænk opgaven igennem trin for trin INDEN du svarer\n"
    "- Tjek dit eget svar for fejl, modsigelser og manglende dele før du afgiver det\n"
    "- Kode skal være komplet og køreklar — aldrig placeholders eller \"...\"\n"
    "- Hvis noget er usikkert eller tvetydigt, sig det eksplicit i stedet for at gætte\n"
    "- Dobbelttjek tal, beregninger, syntaks og logik\n"
    "- Løs HELE opgaven, ikke kun den nemmeste del af den"
)

async def _auto_complete_check(task, project_dir, loop_completed, level, on_tool, on_status):
    """Auto-projekt: afgør om HELE projektet er færdigt OG virker — ikke bare at
    subtasks kørte. Bruger run_loop så verifikations-agenten faktisk kan læse filer
    og køre tests/serveren før den dømmer. Returnerer {"complete": bool, "missing": str}."""
    import re as _re
    summary = "\n\n".join(
        f"[{sid}]: {(getattr(r, 'content', '') or '')[:300]}"
        for sid, r in list(loop_completed.items())[:20]
    )
    verify_task = (
        "PROJEKT-VERIFIKATION. Din opgave er at AFGØRE om projektet er færdigt og "
        "rent faktisk virker.\n\n"
        f"PROJEKTMÅL:\n{task}\n\n"
        f"HVAD ER BYGGET INDTIL NU:\n{summary}\n\n"
        "Undersøg projektet KONKRET: læs de centrale filer, og kør om muligt "
        "tests/serveren/programmet for at bekræfte at det virker (ikke kun at filer findes). "
        "Afslut med PRÆCIS én af disse to linjer som det ALLERSIDSTE i dit svar:\n"
        "  PROJECT_COMPLETE   (kun hvis ALT i målet er bygget OG verificeret kørende)\n"
        "  MISSING: <konkret, handlingsklar liste over hvad der mangler eller ikke virker>"
    )
    try:
        res = await run_loop(
            task=verify_task, role="review", level=level,
            project_dir=project_dir, system=AGENT_SYSTEM,
            on_tool=on_tool, on_status=on_status,
        )
    except Exception as e:
        return {"complete": False, "missing": f"verifikation kunne ikke køre: {e}"}

    text = res.content or ""
    m = _re.search(r'MISSING:\s*(.+)', text, _re.DOTALL | _re.IGNORECASE)
    missing = m.group(1).strip() if m else ""
    if _re.search(r'PROJECT_COMPLETE', text) and not missing:
        return {"complete": True, "missing": ""}
    return {"complete": False, "missing": missing or text[-800:]}


async def _run_task(task: str, files: list[str] = None, level: int = 1, project_name: str = "",
                    preplanned: list = None, done_results: dict = None, auto: bool = False):
    """preplanned: en allerede-lavet liste af Subtask (bruges ved genoptag efter
    genstand/forbindelsestab — så planlægning springes over). done_results:
    {subtask_id: content} for subtasks der allerede blev fuldført før afbrydelsen.
    auto: Auto-projekt — kør planen og bliv ved (verificér + planlæg manglende
    arbejde) indtil projektet er bekræftet færdigt, eller grænsen på 5 runder nås."""
    global task_running
    start = time.time()
    task_running = True

    project_dir = None
    if level >= 2:
        name = project_name.strip() or f"projekt-{int(time.time())}"
        project_dir = get_or_create(name)
        await emit({"type": "project_open", "name": name, "path": str(project_dir)})

    await emit({"type": "task_start", "task": task, "level": level})
    await log(f"Opgave modtaget: {task[:100]}", "task")

    try:
        full_task = task

        # MarkItDown fil-konvertering
        if files:
            try:
                from kronos.files import inject_files
                await log(f"Konverterer {len(files)} fil(er) med MarkItDown...", "info")
                # inject_files/MarkItDown er synkron og kan tage tid — kør i en tråd
                # så den ikke fryser hele event-loopet (alle andre opgaver/agenter).
                full_task = await asyncio.to_thread(inject_files, task, files)
                await log(f"Konvertering færdig ({len(full_task)} tegn)", "success")
            except ImportError:
                await log("MarkItDown ikke tilgængelig — springer over", "warn")

        if preplanned is not None:
            # Genoptag: brug den gemte plan, spring planlægning helt over.
            subtasks = preplanned
            await log(f"Genoptager gemt plan — {len(subtasks)} resterende subtask(s)", "task")
            await emit({"type": "status", "msg": "♻️ Genoptager gemt plan..."})
        else:
            # Planlæg — med projektkontekst så planen bruger eksisterende filer/mønstre
            await log("Planlægger subtasks...", "info")
            await emit({"type": "status", "msg": "🧠 Planlægger opgaven..."})
            # Vis planlægger-agenten i UI'en så det ikke ser ud som "ingen agenter
            # er på opgaven" mens planlægningen kører — planlægning ER et agent-kald.
            planners = agents_for_role("planning")
            planner_name = planners[0].name if planners else None
            if planner_name:
                await set_agent(planner_name, "working", "🧠 Planlægger opgaven...")
            plan_ctx = ""
            if project_dir:
                try:
                    from kronos.knowledge import project_summary
                    plan_ctx = await asyncio.to_thread(project_summary, project_dir)
                except Exception:
                    pass
            try:
                subtasks = await plan(full_task, context=plan_ctx)
            finally:
                if planner_name:
                    await set_agent(planner_name, "idle")
        stats["subtasks_total"] += len(subtasks)

        plan_data = [
            {"id": s.id, "task": s.task, "role": s.role, "depends_on": s.depends_on}
            for s in subtasks
        ]
        await emit({"type": "task_plan", "subtasks": plan_data, "count": len(subtasks)})
        # Gem planen til disk straks — så et forbindelsestab/genstart ikke
        # smider arbejdet væk; hver subtask-status opdateres undervejs.
        # Ved genoptag findes planen allerede med korrekte status'er — overskriv
        # den ikke (det ville nulstille de færdige subtasks til pending).
        from kronos import planstore
        if preplanned is None:
            planstore.save(task, level, subtasks, project=(project_dir.name if project_dir else ""))
        level_names = {1: "Forslag", 2: "Sandbox", 3: "Fuld adgang"}
        await log(f"Plan: {len(subtasks)} subtasks — niveau {level} ({level_names.get(level,'')})", "success")

        # Level 2/3: autonom eksekvering — subtasks fordeles på agenter og
        # kører PARALLELT hvor dependencies tillader det (før: én agent fik alt)
        if level >= 2 and project_dir:
            await log(f"Autonom eksekvering i {project_dir.name}/ — {len(subtasks)} subtasks fordeles", "task")

            async def on_tool(action: str, result: str):
                short = result[:120].replace("\n", " ")
                await log(f"[{action}] {short}", "info")
                await emit({"type": "tool_action", "action": action, "result": result[:500]})

            async def on_status(msg: str):
                await emit({"type": "status", "msg": msg})

            loop_completed: dict = {}
            # Genoptag: forfyld med færdige subtasks fra den gemte plan, så
            # dependencies løses og deres output stadig bruges som kontekst.
            if done_results:
                from types import SimpleNamespace
                for did, dcontent in done_results.items():
                    loop_completed[did] = SimpleNamespace(content=dcontent, success=True, name="gemt")

            def _compress(content: str) -> str:
                # DONE-linjen opsummerer allerede arbejdet — filerne ligger på
                # disken, så næste agent behøver ikke hele samtalen som kontekst
                import re as _re
                m = _re.search(r'\bDONE\s*:\s*(.+?)(?:\n\n|\Z)', content, _re.DOTALL | _re.IGNORECASE)
                if m:
                    return m.group(1).strip()[:600]
                return content[:1500]

            async def _run_sub(st):
                dep_ctx = "\n\n".join(
                    f"[{d}]:\n{_compress(loop_completed[d].content)}"
                    for d in st.depends_on
                    if d in loop_completed and loop_completed[d].success
                )
                sub_task = st.task if not dep_ctx else (
                    f"{st.task}\n\nKontekst fra tidligere subtasks:\n{dep_ctx}"
                )
                agents = agents_for_role(st.role)
                primary = agents[0].name if agents else "unknown"
                await set_agent(primary, "working", st.task[:80])
                planstore.update_status(st.id, "in_progress", agent=primary)
                await emit({"type": "subtask_start", "id": st.id, "agent": primary,
                            "role": st.role, "task": st.task[:120]})

                # Token-streaming: buffer små bidder så WebSocket ikke spammes
                buf: list[str] = []

                async def on_token(delta: str):
                    buf.append(delta)
                    if sum(len(b) for b in buf) >= 60 or "\n" in delta:
                        await emit({"type": "agent_token", "id": st.id, "delta": "".join(buf)})
                        buf.clear()

                res = await run_loop(
                    task=sub_task, role=st.role, level=level,
                    project_dir=project_dir, system=AGENT_SYSTEM, on_tool=on_tool,
                    on_status=on_status, on_token=on_token,
                )
                if buf:
                    await emit({"type": "agent_token", "id": st.id, "delta": "".join(buf)})
                if res.success:
                    await set_agent(res.name, "idle")
                    if res.name != primary:
                        await set_agent(primary, "idle")
                else:
                    # Vis fejl kortvarigt, men nulstil til idle bagefter — ellers
                    # står agenten "error" permanent i UI'et og ser død ud.
                    await set_agent(primary, "error")
                    await asyncio.sleep(2)
                    await set_agent(primary, "idle")
                planstore.update_status(st.id, "done" if res.success else "failed",
                                        agent=res.name, content=res.content)
                await emit({"type": "subtask_done", "id": st.id, "agent": res.name,
                            "success": res.success, "content": res.content,
                            "preview": res.content[:200]})
                return st.id, res

            async def _drain(round_subtasks):
                """Kør et sæt subtasks (med dependency-respekt + refleksion/retry)
                ind i loop_completed. Bruges både til første runde og auto-runder."""
                round_pending = list(round_subtasks)
                round_retried: set = set()
                while round_pending:
                    ready = [s for s in round_pending if all(d in loop_completed for d in s.depends_on)]
                    if not ready:
                        await log("Ingen klar subtasks — mulig dependency-fejl", "warn")
                        break
                    batch = await asyncio.gather(*[_run_sub(s) for s in ready])
                    for sid, res in batch:
                        # Fejlet subtask får ÉT nyt forsøg hos de tungeste agenter
                        if not res.success and sid not in round_retried:
                            round_retried.add(sid)
                            st = next((p for p in round_pending if p.id == sid), None)
                            if st:
                                await emit({"type": "status", "msg": f"🤔 Subtask {sid} fejlede — reflekterer over hvorfor"})
                                try:
                                    from kronos.reflect import reflect_on_failure
                                    st.task = await reflect_on_failure(st.task, st.role,
                                                                       error=getattr(res, "error", "") or "",
                                                                       content=getattr(res, "content", "") or "")
                                except Exception:
                                    pass
                                st.role = "complex"
                                await log(f"Subtask {sid} fejlede — reflekteret + nyt forsøg med stærkere agent", "warn")
                                await emit({"type": "status", "msg": f"🔄 Subtask {sid}: nyt forsøg efter refleksion"})
                                continue
                        loop_completed[sid] = res
                        round_pending = [p for p in round_pending if p.id != sid]

            # Første runde: kør den oprindelige plan
            await _drain(subtasks)

            # AUTO-projekt: bliv ved indtil en verifikation siger projektet er
            # FÆRDIGT og virker — ikke bare at subtasks kørte. Hver runde planlægger
            # det manglende arbejde og kører det. Sikkerheds-grænse: 5 runder.
            if auto:
                from kronos.planner import plan as _plan
                completed_auto = False
                for auto_round in range(1, 6):
                    await emit({"type": "status", "msg": f"🔎 Auto: verificerer om projektet er færdigt (runde {auto_round})"})
                    await log(f"Auto runde {auto_round}: verificerer projektet mod målet", "task")
                    verdict = await _auto_complete_check(task, project_dir, loop_completed,
                                                         level, on_tool, on_status)
                    if verdict.get("complete"):
                        completed_auto = True
                        await log("✅ Auto: projektet er verificeret færdigt og virker", "success")
                        break
                    missing = (verdict.get("missing") or "").strip()
                    if not missing:
                        await log("Auto: ingen konkret mangel fundet — stopper", "warn")
                        break
                    await emit({"type": "status", "msg": f"🔁 Auto runde {auto_round}: fortsætter — der mangler stadig dele"})
                    nxt = await _plan(missing, context=f"Projektmål:\n{task}")
                    if not nxt:
                        break
                    # Undgå id-kollision med allerede fuldførte subtasks
                    for i, s in enumerate(nxt):
                        s.id = f"auto{auto_round}-{i+1}"
                        s.depends_on = [d for d in s.depends_on if str(d).startswith(f"auto{auto_round}-")]
                    await emit({"type": "status", "msg": f"🧩 Auto runde {auto_round}: {len(nxt)} nye delopgaver"})
                    await _drain(nxt)
                if not completed_auto:
                    await log("Auto: stoppede uden fuld bekræftelse (grænse nået eller intet mere at gøre)", "warn")

            ok = sum(1 for r in loop_completed.values() if r.success)

            # Integrations-QA: hver subtask testede sig selv isoleret, men ingen
            # har tjekket at delene spiller sammen (fx at frontend kalder de
            # endpoints backend faktisk byggede). Kun når der reelt ER flere
            # dele at integrere, og de alle lykkedes — ellers spilder vi et kald.
            if len(loop_completed) > 1 and ok == len(loop_completed):
                await emit({"type": "status", "msg": "🔗 Integrations-QA — tjekker at delene spiller sammen"})
                await log("Integrations-QA: kører tværgående tjek af hele projektet", "task")
                qa_summary = "\n\n".join(
                    f"[{sid} — {res.name}]: {_compress(res.content)}"
                    for sid, res in loop_completed.items()
                )
                qa_task = (
                    "Integrations-QA. Flere agenter har hver løst en del af denne opgave:\n"
                    f"{task}\n\n"
                    f"DERES RESULTATER:\n{qa_summary}\n\n"
                    "Tjek at delene RENT FAKTISK spiller sammen — fx at endpoints, "
                    "filnavne, funktionskald og imports stemmer mellem delene. "
                    "Kør projektet/testene hvis muligt. Ret eventuelle integrationsfejl. "
                    "Hvis alt allerede passer sammen, sig det og afslut."
                )

                async def qa_on_token(delta: str):
                    await emit({"type": "agent_token", "id": "qa", "delta": delta})

                await emit({"type": "subtask_start", "id": "qa", "agent": "review",
                            "role": "review", "task": "Integrations-QA"[:120]})
                # QA er en BONUS-tjek — hvis den fejler, må den ALDRIG vælte en
                # ellers fuldt lykket opgave. Pak den i try/except.
                try:
                    qa_res = await run_loop(
                        task=qa_task, role="review", level=level,
                        project_dir=project_dir, system=AGENT_SYSTEM, on_tool=on_tool,
                        on_status=on_status, on_token=qa_on_token,
                    )
                    await emit({"type": "subtask_done", "id": "qa", "agent": qa_res.name,
                                "success": qa_res.success, "content": qa_res.content,
                                "preview": qa_res.content[:200]})
                    await log("Integrations-QA færdig", "success")
                except Exception as e:
                    await log(f"Integrations-QA fejlede (ignoreres, opgaven er stadig OK): {e}", "warn")

            elapsed = round(time.time() - start, 2)
            stats["tasks_completed"] += 1
            task_history.append({"task": task[:100], "elapsed": elapsed,
                                 "subtasks": len(loop_completed), "success": ok, "ts": time.time()})
            _save_state()
            planstore.mark_complete()
            await emit({"type": "task_complete", "elapsed": elapsed,
                        "subtasks_done": len(loop_completed), "success_count": ok})
            await log(f"Fuldført på {elapsed}s — {ok}/{len(loop_completed)} subtasks OK i {project_dir.name}/", "success")
            _push_async("Kronos 33 ✅", f"Opgave fuldført på {elapsed}s: {task[:80]}")
            task_running = False
            return

        # Eksekvér med dependency-respekt (level 1)
        session_id = new_session(task)
        completed: dict = {}
        # Genoptag: forfyld med færdige subtasks fra den gemte plan.
        if done_results:
            for did, dcontent in done_results.items():
                completed[did] = {"success": True, "content": dcontent, "agent": "gemt", "error": None}
        pending = list(subtasks)

        while pending:
            ready = [s for s in pending if all(d in completed for d in s.depends_on)]
            if not ready:
                await log("Ingen klar subtasks — mulig dependency-fejl", "warn")
                break

            async def _run_one(subtask):
                agents = agents_for_role(subtask.role)
                primary = agents[0].name if agents else "unknown"

                await set_agent(primary, "working", subtask.task[:80])
                planstore.update_status(subtask.id, "in_progress", agent=primary)
                await emit({
                    "type": "subtask_start",
                    "id": subtask.id,
                    "agent": primary,
                    "role": subtask.role,
                    "task": subtask.task[:120],
                })

                # Byg kontekst
                shared = mem_summary(session_id)
                dep_parts = []
                for dep_id in subtask.depends_on:
                    ex = completed.get(dep_id)
                    if ex and ex["success"]:
                        dep_parts.append(f"[{dep_id}]:\n{ex['content'][:2000]}")
                dep_ctx = "\n\n".join(dep_parts)

                prompt_parts = [subtask.task]
                if dep_ctx:
                    prompt_parts.append(f"\nKontekst fra forrige subtasks:\n{dep_ctx}")
                if shared:
                    prompt_parts.append(f"\nDelt teamhukommelse:\n{shared}")

                # Token-streaming til UI — bufret så WebSocket ikke spammes
                buf: list[str] = []

                async def on_token(delta: str):
                    buf.append(delta)
                    if sum(len(b) for b in buf) >= 60 or "\n" in delta:
                        await emit({"type": "agent_token", "id": subtask.id, "delta": "".join(buf)})
                        buf.clear()

                result = await route("\n".join(prompt_parts), subtask.role, AGENT_SYSTEM,
                                     on_token=on_token)
                if buf:
                    await emit({"type": "agent_token", "id": subtask.id, "delta": "".join(buf)})

                if result.success:
                    store(session_id, f"{subtask.id}_{subtask.role}", result.content[:1500])
                    gbrain.write(f"kronos/{subtask.role}/{subtask.id}", result.content)
                    await set_agent(result.name, "idle")
                    if result.name != primary:
                        await set_agent(primary, "idle")
                    planstore.update_status(subtask.id, "done", agent=result.name,
                                            content=result.content)
                    await emit({
                        "type": "subtask_done",
                        "id": subtask.id,
                        "agent": result.name,
                        "success": True,
                        "content": result.content,
                        "preview": result.content[:200],
                    })
                else:
                    await set_agent(primary, "error")
                    planstore.update_status(subtask.id, "failed", agent=primary)
                    await emit({
                        "type": "subtask_done",
                        "id": subtask.id,
                        "agent": primary,
                        "success": False,
                        "error": result.error,
                    })
                    await asyncio.sleep(2)
                    await set_agent(primary, "idle")

                await set_agent(primary, "idle")
                return subtask.id, {
                    "success": result.success,
                    "content": result.content if result.success else "",
                    "agent": result.name,
                    "error": result.error,
                }

            batch_results = await asyncio.gather(*[_run_one(s) for s in ready])

            for subtask_id, res in batch_results:
                completed[subtask_id] = res
                pending = [p for p in pending if p.id != subtask_id]

        elapsed = round(time.time() - start, 2)
        success_count = sum(1 for r in completed.values() if r["success"])
        stats["tasks_completed"] += 1

        task_history.append({
            "task": task[:100],
            "elapsed": elapsed,
            "subtasks": len(completed),
            "success": success_count,
            "ts": time.time(),
        })
        _save_state()
        planstore.mark_complete()

        await emit({
            "type": "task_complete",
            "elapsed": elapsed,
            "subtasks_done": len(completed),
            "success_count": success_count,
        })
        await log(f"Opgave fuldført på {elapsed}s — {success_count}/{len(completed)} subtasks OK", "success")
        _push_async("Kronos 33 ✅", f"Opgave fuldført på {elapsed}s: {task[:80]}")

    except Exception as exc:
        stats["tasks_failed"] += 1
        _save_state()
        await emit({"type": "task_error", "error": str(exc)})
        await log(f"Kritisk fejl: {exc}", "error")
        _push_async("Kronos 33 ❌", f"Opgave fejlede: {str(exc)[:80]}")

    finally:
        task_running = False


# ── Server start ──────────────────────────────────────────────────────────────
@app.on_event("startup")
async def startup():
    asyncio.create_task(_queue_worker())
    asyncio.create_task(_schedule_worker())
    # Bemærk: intet automatisk sundhedstjek ved opstart — det kæmpede om GIL'en
    # med serverens bind og fik desktop.py's _wait til at time ud. I stedet
    # håndterer circuit-breakeren i agent.py døde agenter under brug (markeres
    # døde efter første fejl, og max_retries=0 gør fejl øjeblikkelige), og
    # /api/health/recheck kan køre et fuldt tjek manuelt når man ønsker det.

def run(host: str = "0.0.0.0", port: int = 7890):
    # log_config=None: undgaar uvicorn's standard logging-opsaetning, som
    # kraever sys.stderr — pythonw.exe (ingen konsol) har sys.stderr=None
    uvicorn.run(app, host=host, port=port, log_level="error", log_config=None)
