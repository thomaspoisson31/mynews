from __future__ import annotations

import asyncio
import logging
import secrets
from datetime import datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from dotenv import load_dotenv
from fastapi import Depends, FastAPI, HTTPException, Query, Request, status
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

load_dotenv()

from app.auth import (  # noqa: E402
    OAUTH_STATE_COOKIE,
    SESSION_COOKIE_NAME,
    SESSION_MAX_AGE,
    build_google_login_url,
    create_session_token,
    exchange_code_for_user,
    get_current_user,
    is_email_allowed,
    sign_oauth_state,
    verify_oauth_state,
)
from app.config import Settings, get_settings  # noqa: E402
from app.demo_data import get_demo_archives, get_demo_edition  # noqa: E402
from app.drive_client import DriveClient  # noqa: E402
from app.generator import run_generation_pipeline  # noqa: E402

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger(__name__)

BASE_DIR = Path(__file__).resolve().parent.parent
templates = Jinja2Templates(directory=str(BASE_DIR / "templates"))

# French date formatter helper for Jinja2 templates
_FR_MONTHS = [
    "", "janvier", "février", "mars", "avril", "mai", "juin",
    "juillet", "août", "septembre", "octobre", "novembre", "décembre",
]
_FR_WEEKDAYS = [
    "Lundi", "Mardi", "Mercredi", "Jeudi", "Vendredi", "Samedi", "Dimanche",
]


def format_fr_date(date_str: str) -> str:
    try:
        dt = datetime.strptime(date_str[:10], "%Y-%m-%d")
        return f"{_FR_WEEKDAYS[dt.weekday()]} {dt.day} {_FR_MONTHS[dt.month]} {dt.year}"
    except Exception:
        return date_str


def format_fr_short(date_str: str) -> str:
    try:
        dt = datetime.strptime(date_str[:10], "%Y-%m-%d")
        return f"{dt.day:02d} {_FR_MONTHS[dt.month][:4]}."
    except Exception:
        return date_str


def format_fr_datetime(iso_str: str, tz_name: str = "Europe/Paris") -> str:
    if not iso_str:
        return "Inconnue"
    try:
        dt = datetime.fromisoformat(iso_str.replace("Z", "+00:00"))
        dt = dt.astimezone(ZoneInfo(tz_name))
        return f"{dt.day} {_FR_MONTHS[dt.month]} {dt.year} à {dt.hour:02d}h{dt.minute:02d}"
    except Exception:
        return iso_str


templates.env.filters["fr_date"] = format_fr_date
templates.env.filters["fr_short"] = format_fr_short
templates.env.filters["fr_datetime"] = format_fr_datetime

app = FastAPI(title="Mon Mini-Journal", docs_url=None, redoc_url=None)
app.mount("/static", StaticFiles(directory=str(BASE_DIR / "static")), name="static")


def _extract_cron_token(request: Request) -> str:
    auth_header = request.headers.get("Authorization", "").strip()
    if auth_header.lower().startswith("bearer "):
        return auth_header[7:].strip().strip('"').strip("'")
    header_token = request.headers.get("X-Cron-Secret", "").strip().strip('"').strip("'")
    if header_token:
        return header_token
    return request.query_params.get("token", "").strip()


def _is_valid_cron_request(request: Request, settings: Settings) -> bool:
    if not settings.cron_secret:
        logger.warning("Cron auth : CRON_SECRET est vide côté serveur.")
        return False
    provided = _extract_cron_token(request)
    if not provided:
        logger.warning(
            "Cron auth : aucun jeton reçu (headers=%s).",
            [k for k in request.headers.keys() if k.lower() in {"authorization", "x-cron-secret"}],
        )
        return False
    ok = secrets.compare_digest(provided, settings.cron_secret)
    if not ok:
        logger.warning(
            "Cron auth : jeton invalide (longueur reçue=%d, attendue=%d).",
            len(provided),
            len(settings.cron_secret),
        )
    return ok


@app.get("/health")
async def health() -> dict[str, Any]:
    """Stateless health check for Render.com."""
    settings = get_settings()
    return {
        "status": "ok",
        "stateless": True,
        "demo_mode": settings.demo_mode,
        "drive_configured": settings.drive_configured,
        "oauth_configured": settings.oauth_configured,
        "gemini_configured": settings.gemini_configured,
    }


@app.get("/privacy", response_class=HTMLResponse)
async def privacy_page(request: Request, settings: Settings = Depends(get_settings)):
    """Public privacy policy page required for Google OAuth app publication."""
    return templates.TemplateResponse(
        request,
        "privacy.html",
        {
            "app_name": settings.app_name,
            "updated_date": "30 décembre 2026",
        },
    )


@app.get("/login", response_class=HTMLResponse)
async def login_page(request: Request, settings: Settings = Depends(get_settings)):
    user = get_current_user(request, settings)
    if user:
        return RedirectResponse(url="/", status_code=302)
    return templates.TemplateResponse(
        request,
        "login.html",
        {
            "app_name": settings.app_name,
            "oauth_configured": settings.oauth_configured,
            "demo_mode": settings.demo_mode,
            "error": request.query_params.get("error", ""),
        },
    )


@app.get("/auth/login")
async def auth_login(settings: Settings = Depends(get_settings)):
    if not settings.oauth_configured:
        return RedirectResponse(url="/login?error=oauth_non_configure", status_code=302)
    login_url, state = build_google_login_url(settings)
    response = RedirectResponse(url=login_url, status_code=302)
    response.set_cookie(
        key=OAUTH_STATE_COOKIE,
        value=sign_oauth_state(settings, state),
        max_age=600,
        httponly=True,
        secure=settings.is_production,
        samesite="lax",
    )
    return response


@app.get("/auth/callback")
async def auth_callback(
    request: Request,
    code: str | None = None,
    state: str | None = None,
    error: str | None = None,
    settings: Settings = Depends(get_settings),
):
    if error:
        return RedirectResponse(url=f"/login?error={error}", status_code=302)
    if not code or not verify_oauth_state(request, settings, state):
        return RedirectResponse(url="/login?error=state_invalide", status_code=302)

    try:
        user_info = await exchange_code_for_user(settings, code)
    except Exception as exc:
        logger.exception("Erreur OAuth callback : %s", exc)
        return RedirectResponse(url="/login?error=oauth_echec", status_code=302)

    email = str(user_info.get("email", "")).lower()
    if not user_info.get("email_verified", False) or not is_email_allowed(settings, email):
        logger.warning("Tentative d'accès refusée pour l'email : %s", email)
        return templates.TemplateResponse(
            request,
            "error.html",
            {
                "app_name": settings.app_name,
                "status_code": 403,
                "title": "Accès réservé",
                "message": (
                    f"Le compte Google ({email}) n'est pas autorisé à consulter "
                    "ce mini-journal privé."
                ),
            },
            status_code=403,
        )

    token = create_session_token(settings, user_info)
    response = RedirectResponse(url="/", status_code=302)
    response.delete_cookie(OAUTH_STATE_COOKIE)
    response.set_cookie(
        key=SESSION_COOKIE_NAME,
        value=token,
        max_age=SESSION_MAX_AGE,
        httponly=True,
        secure=settings.is_production,
        samesite="lax",
    )
    return response


@app.get("/logout")
async def logout():
    response = RedirectResponse(url="/login", status_code=302)
    response.delete_cookie(SESSION_COOKIE_NAME)
    return response


@app.get("/", response_class=HTMLResponse)
async def journal_home(
    request: Request,
    date: str | None = Query(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$"),
    settings: Settings = Depends(get_settings),
):
    user = get_current_user(request, settings)
    if not user:
        return RedirectResponse(url="/login", status_code=302)

    edition = None
    archives = []
    config_error = ""
    is_demo = False

    if settings.drive_configured:
        try:
            drive = DriveClient(settings)
            archives = drive.list_archives()
            edition = drive.read_edition(date)
        except Exception as exc:
            logger.exception("Erreur de lecture Google Drive : %s", exc)
            config_error = f"Impossible de lire Google Drive : {exc}"
    elif settings.demo_mode:
        is_demo = True
        archives = get_demo_archives()
        edition = get_demo_edition(date)
    else:
        config_error = (
            "Google Drive n'est pas encore configuré. "
            "Renseignez GOOGLE_DRIVE_FOLDER_ID et GOOGLE_SERVICE_ACCOUNT_JSON "
            "(ou activez DEMO_MODE=true pour prévisualiser l'interface)."
        )

    featured = None
    others = []
    tags_present: list[str] = []
    if edition and edition.articles:
        for art in edition.articles:
            if art.is_featured and featured is None:
                featured = art
            else:
                others.append(art)
        if featured is None and others:
            featured = others.pop(0)
        for art in edition.articles:
            if art.tag not in tags_present:
                tags_present.append(art.tag)

    return templates.TemplateResponse(
        request,
        "journal.html",
        {
            "app_name": edition.journal_title if edition else settings.app_name,
            "user": user,
            "edition": edition,
            "featured": featured,
            "articles": others,
            "archives": archives,
            "selected_date": date or (edition.edition_date if edition else ""),
            "tags_present": tags_present,
            "config_error": config_error,
            "is_demo": is_demo,
            "timezone": settings.timezone,
            "can_refresh": settings.drive_configured and settings.gemini_configured,
        },
    )


@app.get("/api/editions")
async def api_list_editions(request: Request, settings: Settings = Depends(get_settings)):
    user = get_current_user(request, settings)
    if not user:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Non authentifié.")
    if settings.drive_configured:
        archives = DriveClient(settings).list_archives()
        return {"editions": [m.model_dump() for m in archives]}
    if settings.demo_mode:
        return {"editions": [m.model_dump() for m in get_demo_archives()]}
    raise HTTPException(status_code=503, detail="Google Drive non configuré.")


@app.get("/api/editions/{date_str}")
async def api_get_edition(
    date_str: str,
    request: Request,
    settings: Settings = Depends(get_settings),
):
    user = get_current_user(request, settings)
    if not user:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Non authentifié.")
    if settings.drive_configured:
        edition = DriveClient(settings).read_edition(date_str)
        if not edition:
            raise HTTPException(status_code=404, detail="Édition introuvable.")
        return edition.model_dump()
    if settings.demo_mode:
        return get_demo_edition(date_str).model_dump()
    raise HTTPException(status_code=503, detail="Google Drive non configuré.")


# Transient in-memory state for background generation (zero disk persistence).
# The generated edition itself is always persisted exclusively on Google Drive.
_generation_state: dict[str, Any] = {
    "status": "idle",  # idle | running | done | error
    "step": "",
    "started_at": "",
    "finished_at": "",
    "result": None,
    "error": "",
}
_generation_task: asyncio.Task[None] | None = None


def _is_authorized_for_generation(request: Request, settings: Settings) -> bool:
    is_cron = _is_valid_cron_request(request, settings)
    user = get_current_user(request, settings)
    is_admin = bool(user and not user.get("is_demo"))
    return is_cron or is_admin


async def _run_generation_background(settings: Settings) -> None:
    _generation_state.update(
        {
            "status": "running",
            "step": "Démarrage…",
            "started_at": datetime.now(ZoneInfo(settings.timezone)).isoformat(),
            "finished_at": "",
            "result": None,
            "error": "",
        }
    )

    def _on_step(msg: str) -> None:
        _generation_state["step"] = msg

    try:
        result = await run_generation_pipeline(settings, on_step=_on_step)
        _generation_state.update(
            {
                "status": "done",
                "step": "Terminé",
                "finished_at": datetime.now(ZoneInfo(settings.timezone)).isoformat(),
                "result": result,
                "error": "",
            }
        )
    except Exception as exc:
        logger.exception("Échec de la génération en arrière-plan : %s", exc)
        _generation_state.update(
            {
                "status": "error",
                "step": "Erreur",
                "finished_at": datetime.now(ZoneInfo(settings.timezone)).isoformat(),
                "result": None,
                "error": str(exc),
            }
        )


@app.get("/api/generate/status")
async def api_generate_status(request: Request, settings: Settings = Depends(get_settings)):
    if not _is_authorized_for_generation(request, settings):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Non authentifié.",
        )
    return JSONResponse(content=_generation_state, status_code=200)


@app.post("/api/generate")
async def api_generate(request: Request, settings: Settings = Depends(get_settings)):
    """
    Triggers background generation of today's edition and saves it to Google Drive /archives/.
    Returns HTTP 202 immediately so Render's proxy and cron-job.org never hit a 502/timeout.
    """
    global _generation_task

    if not _is_authorized_for_generation(request, settings):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Accès refusé. Fournissez un CRON_SECRET valide ou connectez-vous.",
        )

    if not settings.drive_configured or not settings.gemini_configured:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Google Drive ou Gemini API non configuré.",
        )

    if _generation_task is not None and not _generation_task.done():
        return JSONResponse(
            content={
                "status": "running",
                "step": _generation_state.get("step", "Génération en cours…"),
                "message": "Une génération est déjà en cours.",
            },
            status_code=202,
        )

    _generation_task = asyncio.create_task(_run_generation_background(settings))
    return JSONResponse(
        content={
            "status": "started",
            "step": "Démarrage…",
            "message": "Génération lancée en arrière-plan.",
        },
        status_code=202,
    )
