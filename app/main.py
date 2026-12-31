import re
from contextlib import asynccontextmanager

from apscheduler.schedulers.background import BackgroundScheduler
from fastapi import Depends, FastAPI, Request
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.services.audit.audit_anchor import run_anchor_job
from app.core.config import settings
from app.models.models import User
from app.services.notifications.push_notifications import send_push
from app.services.notifications.remainders import check_and_send_reminders
from app.api.routers import audit_log, auth, businesses, cheques, invites, members, users
from app.core.security import get_current_user

scheduler = BackgroundScheduler(timezone="Asia/Kolkata")


@asynccontextmanager
async def lifespan(app: FastAPI):
    if settings.environment != "test":
        scheduler.add_job(
            check_and_send_reminders, "interval", hours=1,
            max_instances=1, coalesce=True, id="cheque-reminders", replace_existing=True,
        )
        scheduler.add_job(
            run_anchor_job, "cron", hour=2, minute=0,
            max_instances=1, coalesce=True, id="audit-anchors", replace_existing=True,
        )
        scheduler.start()
    yield
    if scheduler.running:
        scheduler.shutdown(wait=False)


app = FastAPI(title="ChequeFlow Engine", version="1.0", lifespan=lifespan)

if settings.environment in ("dev", "test"):
    cors = {"allow_origin_regex": r"https?://(localhost|127\.0\.0\.1)(:\d+)?"}
else:
    cors = {"allow_origins": settings.cors_origin_list}

app.add_middleware(
    CORSMiddleware,
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["Authorization", "Content-Type", "X-Business-Id", "X-Reauth-Token", "Idempotency-Key"],
    **cors,
)

_CODE_RE = re.compile(r"^[a-z][a-z_]*$")


@app.exception_handler(StarletteHTTPException)
async def http_error(request: Request, exc: StarletteHTTPException):
    detail = exc.detail
    code = detail if isinstance(detail, str) and _CODE_RE.match(detail) else f"http_{exc.status_code}"
    return JSONResponse(
        status_code=exc.status_code,
        content={"detail": detail, "code": code},
        headers=getattr(exc, "headers", None),
    )


@app.exception_handler(RequestValidationError)
async def validation_error(request: Request, exc: RequestValidationError):
    return JSONResponse(
        status_code=422,
        content={"detail": jsonable_encoder(exc.errors()), "code": "validation_error"},
    )


app.include_router(auth.router)
app.include_router(users.router)
app.include_router(cheques.router)
app.include_router(invites.router)
app.include_router(businesses.router)
app.include_router(members.router)
app.include_router(audit_log.router)


@app.get("/")
def read_root():
    return {"status": "ChequeFlow Core Engine Running"}


if settings.environment == "dev":
    @app.post("/_debug/trigger-reminders")
    def debug_trigger_reminders(_: User = Depends(get_current_user)):
        check_and_send_reminders()
        return {"status": "triggered"}

    @app.post("/_debug/test-push")
    def debug_test_push(current_user: User = Depends(get_current_user)):
        return {"sent": send_push(current_user.fcm_token, "Test", "This is a test notification")}