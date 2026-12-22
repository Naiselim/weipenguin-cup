import hmac
import os
import re
from urllib.parse import urlsplit

from fastapi import APIRouter, Depends, Request, Response
from sqlalchemy import func, select

from app import clock, db
from app import schema as t
from app.routers.pages import issue, password_hash
from app.services.common import (
    active,
    candidates,
    check,
    finish,
    public,
    required,
    valid_mmr,
)
from app.services.tournament import elect, new_period, reset, resolve, withdraw
from app.store import Cup, cup_session, digest

router = APIRouter(prefix="/api/ops")
session = Depends(cup_session, scope="function")


def reason(body):
    value = body.get("reason", "")
    check(
        isinstance(value, str) and 0 < len(value.strip()) <= 300,
        "请填写原因，最多 300 字",
        400,
    )
    return value.strip()


@router.post("/login")
def login(body: dict, response: Response, cup: Cup = session):
    secret = os.getenv("OPS_PASSWORD", "")
    check(len(secret) >= 16, "运营口令尚未配置或不足 16 位", 503)
    password = body.get("password")
    if not isinstance(password, str) or not hmac.compare_digest(
        secret.encode(), password.encode()
    ):
        cup.throttle("ops-fail", cup.ip, 5, 900)
        cup.audit("login/failed", actor="guest")
        cup.conn.commit()
        check(False, "运营口令错误", 401)
    cup.conn.execute(
        t.limits.delete().where(t.limits.c.bucket == "ops-fail:" + digest(cup.ip))
    )
    issue(cup, response)
    cup.audit("login")
    return {"ok": True}


@router.post("/logout")
@router.post("/logout-all")
def logout(request: Request, response: Response, cup: Cup = session):
    stmt = t.sessions.delete().where(t.sessions.c.player_id.is_(None))
    if not request.url.path.endswith("-all"):
        stmt = stmt.where(t.sessions.c.digest == cup.ops_token)
    cup.conn.execute(stmt)
    cup.audit(request.url.path)
    response.delete_cookie("ops_session", path="/api/ops")
    return {"ok": True}


@router.get("/audit")
def audit(limit: int = 50, cup: Cup = session):
    return [
        dict(r)
        for r in cup.conn.execute(
            select(t.audit).order_by(t.audit.c.id.desc()).limit(max(1, min(limit, 500)))
        ).mappings()
    ]


@router.get("/state")
def state(cup: Cup = session):
    s = cup.s
    flagged = {
        d.get("player_id")
        for d in cup.conn.scalars(
            select(t.audit.c.detail).where(t.audit.c.action == "signup/review")
        )
    }
    return {
        "status": s["status"],
        "period": cup.period,
        "captains": s["captains"],
        "reserves": s["reserves"],
        "excluded": s["excluded"],
        "audit": audit(30, cup),
        "players": [
            dict(
                **public(p),
                steam_friend_code=p["steam_friend_code"],
                willing_captain=bool(p["willing_captain"]),
                review=p["id"] in flagged,
            )
            for p in active(cup.players)
        ],
    }


def correct(cup, pid, mmr, why, case_id=None):
    check(cup.s["status"] == "score_public", "分数已锁定")
    check(case_id or cup.now < cup.s["submission_deadline"], "延长期只能处理已有工单")
    user = cup.players.get(pid)
    check(user and not user["anonymized_at"], "没有这位选手", 404)
    cup.conn.execute(
        t.players.update().where(t.players.c.id == pid).values(mmr=valid_mmr(mmr))
    )
    cup.audit(
        "score-correct",
        {
            "player_id": pid,
            "old": user["mmr"],
            "new": mmr,
            "reason": why,
            "case_id": case_id,
        },
    )


def exclude(cup, pid, why):
    check(cup.s["status"] in ("signup", "score_public", "score_locked"))
    eligible = candidates(cup.s, cup.players)
    check(any(p["id"] == pid for p in eligible), "该选手已不在候选池")
    check(len(eligible) > 4, "移出后将不足 4 位候选人")
    cup.s["excluded"].append(pid)
    cup.audit("exclude", {"player_id": pid, "reason": why})


def remove(cup, pid, mode, why):
    s, p = cup.s, cup.period
    player = cup.players.get(pid)
    check(player and not player["anonymized_at"], "没有这位选手", 404)
    check(mode in ("delete", "anonymize"), "无效处理方式", 400)
    if s["status"] not in ("finished", "ended_early"):
        check(
            pid not in s["captains"]
            and not (p and pid in p["captains"] and p["status"] != "settled"),
            "请先登记话事人退出，或等当期结束",
        )
    s.setdefault("blocked", []).append(digest(player["nickname"]))
    if pid in s["reserves"]:
        s["reserves"].remove(pid)
    if p and p["status"] in ("idle", "boarding", "closed") and pid in p["present"]:
        p["present"].remove(pid)
    if p and p["status"] in ("boarding", "closed") and pid in p["queue"]:
        p["queue"].remove(pid)
        p["roster"] = []
        reset(p, "boarding")
    if not s["ranking"]:
        s["relations"] = [r for r in s["relations"] if pid not in (r["a"], r["b"])]
        for voter, choices in cup.votes.items():
            if voter == pid:
                cup.conn.execute(t.votes.delete().where(t.votes.c.player_id == pid))
            elif pid in choices:
                cup.conn.execute(
                    t.votes.update()
                    .where(t.votes.c.player_id == voter)
                    .values(choices=[i for i in choices if i != pid])
                )
    cup.conn.execute(t.sessions.delete().where(t.sessions.c.player_id == pid))
    cup.conn.execute(t.usage.delete().where(t.usage.c.player_id == pid))
    related = select(t.cases.c.id).where(
        (t.cases.c.target == pid) | (t.cases.c.author == pid)
    )
    cup.conn.execute(t.evidence.delete().where(t.evidence.c.case_id.in_(related)))
    cup.conn.execute(
        t.cases.update()
        .where((t.cases.c.target == pid) | (t.cases.c.author == pid))
        .values(note="", reply="", extracted=None)
    )
    if mode == "delete" and s["status"] == "signup":
        cup.conn.execute(t.players.delete().where(t.players.c.id == pid))
    else:
        mode = "anonymize"
        cup.conn.execute(
            t.players.update()
            .where(t.players.c.id == pid)
            .values(
                nickname=f"已删除-{pid}",
                steam_friend_code=None,
                positions=[],
                intro="",
                password_hash=None,
                allies=[],
                rivals=[],
                signup_ip_hash=None,
                anonymized_at=cup.now,
                willing_captain=0,
            )
        )
    cup.audit(mode, {"player_id": pid, "reason": why})
    return mode


@router.post("/players/{pid}/delete")
def delete(pid: int, body: dict, cup: Cup = session):
    return {"mode": remove(cup, pid, body.get("mode", "anonymize"), reason(body))}


@router.post("/players/{pid}/reset-password")
def reset_password(pid: int, body: dict, cup: Cup = session):
    check(
        pid in cup.players and not cup.players[pid]["anonymized_at"],
        "没有这位选手",
        404,
    )
    password = body.get("new_password")
    check(isinstance(password, str), "请输入新密码", 400)
    cup.conn.execute(
        t.players.update()
        .where(t.players.c.id == pid)
        .values(password_hash=password_hash(password))
    )
    cup.conn.execute(t.sessions.delete().where(t.sessions.c.player_id == pid))
    cup.audit("reset-password", {"player_id": pid})
    return {"ok": True}


@router.post("/season/candidates/{pid}/exclude")
def exclude_player(pid: int, body: dict, cup: Cup = session):
    exclude(cup, pid, reason(body))
    return {"ok": True}


@router.post("/season/captains/{pid}/{action}")
def replace_captain(pid: int, action: str, body: dict, cup: Cup = session):
    check(action in ("withdraw", "decline"), "未知操作", 404)
    why = reason(body)
    old = cup.s["captains"]
    withdraw(cup, pid, action == "decline")
    cup.audit(
        action, {"player_id": pid, "reason": why, "old": old, "new": cup.s["captains"]}
    )
    return {
        "status": cup.s["status"],
        "captains": cup.s["captains"],
        "reserves": cup.s["reserves"],
    }


@router.post("/seed-titles")
def seed(cup: Cup = session):
    check(not cup.period and cup.s["status"] != "ended_early")
    db.seed_titles(cup.conn)
    cup.audit("seed-titles")
    return {"ok": True}


@router.post("/periods/open")
def open_period(cup: Cup = session):
    new_period(cup.s)
    cup.audit("periods/open", {"period": cup.period["id"]})
    return cup.period


@router.post("/season/{action:path}")
def stage(action: str, body: dict | None = None, cup: Cup = session):
    body = body or {}
    s = cup.s
    old = s["status"]
    detail = {"old": old}
    if action == "league-url":
        url = body.get("league_url")
        check(
            isinstance(url, str)
            and len(url) <= 500
            and url.startswith(("https://", "http://"))
            and re.fullmatch(r'https?://[^\s<>"\x00-\x1f]+', url),
            "请填写有效的联赛网址",
            400,
        )
        try:
            check(urlsplit(url).hostname, "网址缺少域名", 400)
        except ValueError:
            check(False, "无效网址", 400)
        detail.update(previous=s["league_url"], url=url)
        s["league_url"] = url
    elif action == "close-registration":
        check(old == "signup")
        required(s, cup.players)
        s.update(
            status="score_public",
            registration_closed_at=cup.now,
            score_lock_at=cup.now + clock.DAY,
            submission_deadline=cup.now + clock.DAY,
            round=s["round"] + 1,
            relations=resolve(cup.players),
        )
    elif action == "reopen-registration":
        check(old in ("score_public", "score_locked"))
        s.update(
            status="signup",
            registration_closed_at=None,
            score_lock_at=None,
            relations=[],
        )
    elif action == "lock-score":
        check(old == "score_public")
        s.update(status="score_locked", score_lock_at=cup.now)
        update_expiry(cup)
    elif action == "extend-score-lock":
        check(old == "score_public")
        minutes = body.get("minutes")
        check(
            type(minutes) is int and 1 <= minutes <= 1440,
            "顺延时间须在 1–1440 分钟内",
            400,
        )
        detail.update(reason=reason(body), minutes=minutes, previous=s["score_lock_at"])
        s["score_lock_at"] += minutes * 60000
        update_expiry(cup)
    elif action == "score-correct":
        pid = body.get("player_id")
        check(type(pid) is int, "请选择选手", 400)
        correct(cup, pid, body.get("mmr"), reason(body))
        return {"ok": True}
    elif action == "vote/open":
        check(old == "score_locked")
        required(s, cup.players)
        s["status"] = "captain_vote"
    elif action == "vote/close":
        if s["ranking"]:
            return {"status": old, "ranking": s["ranking"]}
        elect(cup)
    elif action == "end":
        check(old not in ("finished", "ended_early"))
        detail["reason"] = reason(body)
        finish(s, cup.now)
    elif action == "init":
        check(False, "S1 赛季已初始化")
    else:
        check(False, "未知操作", 404)
    cup.audit(action, dict(**detail, new=s["status"]))
    return {
        "status": s["status"],
        "ranking": s["ranking"],
        "captains": s["captains"],
        "score_lock_at": s["score_lock_at"],
    }


def update_expiry(cup):
    ids = select(t.cases.c.id).where(t.cases.c.round == cup.s["round"])
    cup.conn.execute(
        t.evidence.update()
        .where(t.evidence.c.case_id.in_(ids))
        .values(expires=cup.s["score_lock_at"] + 7 * clock.DAY)
    )
    cup.s["cleanup_at"] = cup.conn.scalar(select(func.min(t.evidence.c.expires)))
