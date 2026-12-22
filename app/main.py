"""FastAPI entrypoint for the tournament API."""

import os
from contextlib import asynccontextmanager
from urllib.parse import urlsplit

from fastapi import Depends, FastAPI, HTTPException, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy import text

from app import config, db
from app.routers import fish, ops, pages, play, reviews


@asynccontextmanager
async def lifespan(app: FastAPI):
    if not os.getenv("DATABASE_URL") and not os.getenv("VERCEL"):
        db.init_db()
    yield


app = FastAPI(
    title=config.cfg("tournament", "name", default="微企鹅杯"),
    lifespan=lifespan,
    docs_url=None,
    redoc_url=None,
)


def private_response(response: Response):
    response.headers["Cache-Control"] = "private, no-store"


CONTENT_SECURITY_POLICY = (
    "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
    "img-src 'self' data:; connect-src 'self'; object-src 'none'; "
    "base-uri 'self'; form-action 'self'; frame-ancestors 'none'"
)
SECURITY_HEADERS = {
    "Content-Security-Policy": CONTENT_SECURITY_POLICY,
    "X-Frame-Options": "DENY",
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "strict-origin-when-cross-origin",
}


def same_origin_write(request: Request) -> bool:
    origin = request.headers.get("origin")
    if origin is not None:
        try:
            parsed = urlsplit(origin)
        except ValueError:
            return False
        host = request.headers.get("host", "").strip().casefold()
        if (
            parsed.scheme not in ("http", "https")
            or not parsed.netloc
            or not host
            or parsed.netloc.casefold() != host
        ):
            return False
    site = request.headers.get("sec-fetch-site")
    return not site or site.casefold() in ("same-origin", "none")


api_dependencies = [Depends(private_response)]
for module in (pages, ops, play, reviews, fish):
    app.include_router(module.router, dependencies=api_dependencies)


@app.exception_handler(RequestValidationError)
async def invalid(request, exc):
    name = str((exc.errors()[0]["loc"] or ["body"])[-1])
    labels = {
        "mmr": "天梯分须为整数",
        "positions": "请选择常打位置",
        "password": "请提供密码",
        "nickname": "请填写参赛昵称",
        "steam_friend_code": "请填写 Steam 好友代码",
    }
    return JSONResponse(
        {"detail": labels.get(name, "提交内容缺失或格式不正确")},
        400,
        headers={"Cache-Control": "private, no-store"},
    )


@app.exception_handler(HTTPException)
async def problem(request, exc):
    body = exc.detail if isinstance(exc.detail, dict) else {"detail": exc.detail}
    if exc.status_code == 409:
        body.setdefault("code", "state_conflict")
    return JSONResponse(
        body, exc.status_code, headers={"Cache-Control": "private, no-store"}
    )


@app.middleware("http")
async def guard(request: Request, call_next):
    if request.method not in ("GET", "HEAD", "OPTIONS") and not same_origin_write(
        request
    ):
        response = JSONResponse({"detail": "请从本站提交"}, 403)
    else:
        response = await call_next(request)
    for name, value in SECURITY_HEADERS.items():
        response.headers.setdefault(name, value)
    return response


@app.get("/health", dependencies=api_dependencies)
@app.get("/api/health", dependencies=api_dependencies)
def health():
    with db.engine().connect() as conn:
        conn.execute(text("SELECT 1 FROM s1_sessions LIMIT 1"))
    return {"ok": True}


# The Vite dev server runs separately; Vercel builds this directory before serving requests.
app.frontend("/", directory="frontend/dist", fallback="index.html", check_dir=False)
