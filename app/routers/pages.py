import hashlib
import hmac
import os
import re
import secrets

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field, StrictBool, StrictInt

from app import config
from app import schema as t
from app.services.common import active, candidates, check, clean, public, valid_mmr
from app.services.tournament import ranking
from app.store import Cup, cup_session, digest

router = APIRouter(prefix="/api")
session = Depends(cup_session, scope="function")


class Login(BaseModel):
    nickname: str
    password: str


class Profile(BaseModel):
    nickname: str
    password: str = ""
    mmr: StrictInt
    steam_friend_code: str
    positions: list[StrictInt]
    allies: list[str] = Field(default_factory=list)
    rivals: list[str] = Field(default_factory=list)
    intro: str = ""
    willing_captain: StrictBool = False
    invite_code: str = ""


class Ballot(BaseModel):
    candidate_ids: list[StrictInt]


def hashed(password, salt=None):
    salt = salt or secrets.token_hex(16)
    key = hashlib.scrypt(password.encode(), salt=bytes.fromhex(salt), n=2**14, r=8, p=1)
    return salt + "." + key.hex()


def password_hash(password):
    check(
        6 <= len(password) <= 32 and password.strip(),
        "密码需要 6–32 位，不能全为空白",
        400,
    )
    return hashed(password)


def issue(cup, response, pid=None):
    ops = pid is None
    token = secrets.token_urlsafe(32)
    ttl = 43200 if ops else 604800
    cup.conn.execute(t.sessions.delete().where(t.sessions.c.expires <= cup.now))
    cup.conn.execute(
        t.sessions.insert().values(
            digest=digest(token), player_id=pid, expires=cup.now + ttl * 1000
        )
    )
    response.set_cookie(
        "ops_session" if ops else "player_session",
        token,
        max_age=ttl,
        path="/api/ops" if ops else "/",
        httponly=True,
        samesite="lax",
        secure=cup.secure,
    )


def valid_invite(code):
    return not config.INVITE_CODE or hmac.compare_digest(
        code.encode(), config.INVITE_CODE.encode()
    )


@router.post("/invite")
def invite(body: dict, response: Response, cup: Cup = session):
    code = body.get("invite", "")
    check(isinstance(code, str) and valid_invite(code), "邀请码无效", 403)
    response.set_cookie(
        "invite",
        digest(code),
        httponly=True,
        secure=cup.secure,
        samesite="lax",
        max_age=604800,
    )
    return {"ok": True}


def profile(body, cup, pid=None):
    data = body.model_dump(exclude={"password", "invite_code"})
    nickname = clean(body.nickname)
    check(
        1 <= len(nickname) <= 32 and not nickname.startswith("已删除-"),
        "请填写 1–32 字参赛昵称",
        400,
    )
    check(
        not any(
            p["nickname"] == nickname and p["id"] != pid for p in cup.players.values()
        )
        and digest(nickname) not in cup.s.get("blocked", []),
        "昵称已被使用",
        409,
    )
    check(
        re.fullmatch("[0-9]{5,20}", body.steam_friend_code),
        "Steam 好友代码应为 5–20 位数字",
        400,
    )
    valid_mmr(body.mmr)
    check(
        body.positions and set(body.positions) <= {1, 2, 3, 4, 5},
        "请至少选择一个常打位置",
        400,
    )
    check(len(body.intro) <= 120, "自我介绍请控制在 120 字内", 400)
    data.update(
        nickname=nickname,
        positions=sorted(set(body.positions)),
        intro=body.intro.strip(),
        willing_captain=int(body.willing_captain),
    )
    names = {nickname}
    for kind in ("allies", "rivals"):
        values = [clean(v) for v in data[kind] if clean(v)]
        check(
            len(values) <= 2 and all(len(v) <= 32 for v in values),
            "战友和宿敌各最多 2 人，每个昵称最多 32 字",
            400,
        )
        check(
            not names.intersection(values) and len(values) == len(set(values)),
            "关系不能重复，也不能填写自己",
            400,
        )
        names.update(values)
        data[kind] = values
    if body.password or not pid:
        data["password_hash"] = password_hash(body.password)
    return data


@router.post("/signup")
def signup(body: Profile, request: Request, response: Response, cup: Cup = session):
    check(cup.s["status"] == "signup", "报名已截止")
    check(not cup.me, "已报名，请到我的报名修改资料")
    cup.throttle("signup-fail", cup.ip, 30, 3600, False)
    try:
        check(
            valid_invite(body.invite_code)
            or hmac.compare_digest(
                request.cookies.get("invite", "").encode(),
                digest(config.INVITE_CODE).encode(),
            ),
            "请使用有效邀请码",
            403,
        )
        data = profile(body, cup)
    except HTTPException:
        cup.throttle("signup-fail", cup.ip, 30, 3600)
        cup.conn.commit()
        raise
    ip_hash = digest(cup.ip)
    pid = cup.conn.scalar(
        t.players.insert()
        .values(**data, created_at=cup.now, signup_ip_hash=ip_hash)
        .returning(t.players.c.id)
    )
    if (
        sum(
            p["signup_ip_hash"] == ip_hash and p["created_at"] > cup.now - 3600000
            for p in cup.players.values()
        )
        >= 5
    ):
        cup.audit("signup/review", {"player_id": pid})
    issue(cup, response, pid)
    return {"ok": True, "player_id": pid}


@router.post("/login")
def login(body: Login, response: Response, cup: Cup = session):
    name = clean(body.nickname)
    for bucket, key in (("login-ip", cup.ip), ("login-name", name)):
        cup.throttle(bucket, key, 10, 900, False)
    user = next((p for p in active(cup.players) if p["nickname"] == name), None)
    expected = user["password_hash"] if user else "0" * 32 + "."
    if len(body.password) > 32 or not hmac.compare_digest(
        hashed(body.password, expected.split(".")[0]), expected
    ):
        for bucket, key in (("login-ip", cup.ip), ("login-name", name)):
            cup.throttle(bucket, key, 10, 900)
        cup.conn.commit()
        check(False, "昵称或密码错误", 401)
    issue(cup, response, user["id"])
    return {"ok": True}


@router.post("/logout")
def logout(response: Response, cup: Cup = session):
    cup.conn.execute(
        t.sessions.delete().where(
            t.sessions.c.digest == cup.token, t.sessions.c.player_id.is_not(None)
        )
    )
    response.delete_cookie("player_session")
    return {"ok": True}


@router.get("/me")
def me(cup: Cup = session):
    p = cup.players[cup.require()]
    return dict(
        **public(p),
        steam_friend_code=p["steam_friend_code"],
        allies=p["allies"],
        rivals=p["rivals"],
        willing_captain=bool(p["willing_captain"]),
        editable=cup.s["status"] == "signup",
    )


@router.put("/me")
def edit(body: Profile, response: Response, cup: Cup = session):
    pid = cup.require()
    check(cup.s["status"] == "signup", "报名已截止，资料锁定")
    data = profile(body, cup, pid)
    cup.conn.execute(t.players.update().where(t.players.c.id == pid).values(**data))
    if body.password:
        cup.conn.execute(t.sessions.delete().where(t.sessions.c.player_id == pid))
        issue(cup, response, pid)
    return {"ok": True}


@router.get("/season")
@router.get("/home")
def home(request: Request, cup: Cup = session):
    s, p = cup.s, cup.period
    mine = cup.players.get(cup.me)
    caps = p["captains"] if p and p["status"] != "settled" else s["captains"]
    return {
        "status": s["status"],
        "stage_label": config.STAGE_LABELS[s["status"]],
        "league_url": s["league_url"],
        "period": p["id"] if p else None,
        "period_status": p["status"] if p else None,
        "periods_total": s["periods_total"],
        "current_player": {
            "id": cup.me,
            "nickname": mine["nickname"],
            "captain": cup.me in caps,
        }
        if mine
        else None,
        "registration_closed_at": s["registration_closed_at"],
        "score_lock_at": s["score_lock_at"],
        "server_now_ms": cup.now,
        "player_count": len(active(cup.players)),
        "candidate_count": len(candidates(s, cup.players)),
        "invite_required": bool(
            config.INVITE_CODE
            and request.cookies.get("invite") != digest(config.INVITE_CODE)
        ),
        "preview": os.getenv("CUP_PREVIEW") == "1",
        "captains": s["captains"],
        "reserves": s["reserves"],
        "substitutions": s["substitutions"],
    }


@router.get("/vote")
def get_vote(cup: Cup = session):
    s = cup.s
    rows = s["ranking"] or (
        ranking(s, cup.players, cup.votes) if s["registration_closed_at"] else []
    )
    return {
        "status": s["status"],
        "candidates": [{**public(cup.players[r["player_id"]]), **r} for r in rows],
        "my_votes": cup.votes.get(cup.me, []),
        "can_vote": bool(cup.me and s["status"] == "captain_vote"),
        "ranking": s["ranking"],
    }


@router.put("/vote")
def vote(body: Ballot, cup: Cup = session):
    pid = cup.require()
    check(cup.s["status"] == "captain_vote", "当前未开放投票")
    ids = body.candidate_ids
    check(len(ids) <= 4 and len(set(ids)) == len(ids), "最多选择四人，不能重复", 400)
    check(
        set(ids) <= {p["id"] for p in candidates(cup.s, cup.players)},
        "只能投给有效候选人",
        400,
    )
    cup.audit("vote", {"old": cup.votes.get(pid, []), "new": ids})
    cup.conn.execute(t.votes.delete().where(t.votes.c.player_id == pid))
    cup.conn.execute(t.votes.insert().values(player_id=pid, choices=ids))
    return {"ok": True, "votes": ids}
