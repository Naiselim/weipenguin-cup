"""One small S1 competition. Serialize transitions, keep ordinary polling read-only."""

import hashlib
import os
from copy import deepcopy
from functools import cached_property

from fastapi import Request, Response
from sqlalchemy import func, select

from app import clock, db
from app import schema as t
from app.services.common import check
from app.services.tournament import advance


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


def ip(request):
    if os.getenv("VERCEL"):
        forwarded = request.headers.get("x-forwarded-for", "").split(",")[-1].strip()
        if forwarded:
            return forwarded
    return request.client.host if request.client else "unknown"


def load(conn, write):
    query = select(t.season.c.state).where(t.season.c.id == 1)
    if conn.dialect.name == "sqlite":
        conn.exec_driver_sql("BEGIN IMMEDIATE" if write else "BEGIN")
    elif not write:
        # Read one consistent snapshot for state, rosters and ledger during a settlement.
        conn.exec_driver_sql(
            "SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY"
        )
    if write:
        query = query.with_for_update()
    return conn.scalar(query)


class Cup:
    def __init__(self, conn, s, now):
        self.conn, self.s, self.now = conn, s, now
        self.original = deepcopy(s)
        self.actor = "guest"

    @property
    def period(self):
        return self.s["periods"][-1] if self.s["periods"] else None

    @cached_property
    def players(self):
        return {
            p["id"]: dict(p) for p in self.conn.execute(select(t.players)).mappings()
        }

    @cached_property
    def votes(self):
        return {r.player_id: r.choices for r in self.conn.execute(select(t.votes))}

    @cached_property
    def ledger(self):
        return [
            dict(r)
            for r in self.conn.execute(
                select(t.ledger).order_by(t.ledger.c.id)
            ).mappings()
        ]

    def record(self, entries):
        if entries:
            self.conn.execute(t.ledger.insert(), entries)
            self.__dict__.pop("ledger", None)

    def audit(self, action, detail=None, actor=None):
        self.conn.execute(
            t.audit.insert().values(
                at=self.now,
                actor=actor or self.actor,
                action=action,
                detail=detail or {},
            )
        )

    def save(self):
        if self.original != self.s:
            self.conn.execute(
                t.season.update().where(t.season.c.id == 1).values(state=self.s)
            )

    def due(self):
        s, p = self.s, self.period
        return (
            (s["status"] == "score_public" and self.now >= s["score_lock_at"])
            or (
                s["status"] == "ongoing"
                and p
                and p["status"] == "drafting"
                and self.now > p["deadline"]
            )
            or (s.get("cleanup_at") and self.now >= s["cleanup_at"])
            or (
                s["ended_at"]
                and not s.get("purged")
                and self.now >= s["ended_at"] + 30 * clock.DAY
            )
        )

    def tick(self):
        s, p = self.s, self.period
        if s["status"] == "score_public" and self.now >= s["score_lock_at"]:
            s["status"] = "score_locked"
            self.audit("season/lock-score", actor="clock")
        if (
            s["status"] == "ongoing"
            and p["status"] == "drafting"
            and self.now > p["deadline"]
        ):
            advance(self)
        if s.get("cleanup_at") and self.now >= s["cleanup_at"]:
            self.conn.execute(
                t.evidence.delete().where(t.evidence.c.expires <= self.now)
            )
            s["cleanup_at"] = self.conn.scalar(select(func.min(t.evidence.c.expires)))
        if (
            s["ended_at"]
            and not s.get("purged")
            and self.now >= s["ended_at"] + 30 * clock.DAY
        ):
            for table in (
                t.evidence,
                t.cases,
                t.sessions,
                t.votes,
                t.logs,
                t.usage,
                t.limits,
            ):
                self.conn.execute(table.delete())
            for pid in self.players:
                self.conn.execute(
                    t.players.update()
                    .where(t.players.c.id == pid)
                    .values(
                        nickname=f"已删除-{pid}",
                        anonymized_at=self.now,
                        password_hash=None,
                        intro="",
                        steam_friend_code=None,
                        allies=[],
                        rivals=[],
                        signup_ip_hash=None,
                        positions=[],
                        mmr=0,
                        willing_captain=0,
                    )
                )
            for period in s["periods"]:
                for row in period["roster"]:
                    row["mmr"] = 0
                for m in period["matches"] + period.get("snapshot", {}).get(
                    "matches", []
                ):
                    m.pop("dota_match_id", None)
            self.conn.execute(t.audit.update().values(detail={}))
            s.update(purged=True, cleanup_at=None, blocked=[])
            self.audit("season/purge", actor="clock")

    def require(self):
        check(self.me, "请先报名或登录", 401)
        return self.me

    def require_ops(self):
        check(self.ops, "请先登录运营台", 401)

    def throttle(self, bucket, key, limit, seconds, add=True):
        tag = bucket + ":" + digest(str(key))
        count = self.conn.scalar(
            select(func.count())
            .select_from(t.limits)
            .where(t.limits.c.bucket == tag, t.limits.c.at > self.now - seconds * 1000)
        )
        check(count < limit, "操作过于频繁，请稍后再试", 429)
        if add:
            self.conn.execute(t.limits.insert().values(bucket=tag, at=self.now))


def cup_session(request: Request, response: Response):
    write = request.method != "GET"
    now = clock.now_ms()
    with db.engine().connect() as conn:
        cup = Cup(conn, load(conn, write), now)
        if cup.due():
            if not write:
                conn.rollback()
                cup = Cup(conn, load(conn, True), now)
            cup.tick()
            cup.save()
            # Clock events stand even when the following user action is stale or unauthorized.
            conn.commit()
            cup = Cup(conn, load(conn, write), now)
        cup.ip = ip(request)
        cup.secure = bool(os.getenv("VERCEL")) or request.url.scheme == "https"
        cup.me = None
        cup.ops = False
        cup.token = digest(request.cookies.get("player_session", ""))
        cup.ops_token = digest(request.cookies.get("ops_session", ""))
        if request.cookies:
            for row in conn.execute(
                select(t.sessions).where(
                    t.sessions.c.digest.in_([cup.token, cup.ops_token]),
                    t.sessions.c.expires > now,
                )
            ):
                if row.player_id and row.digest == cup.token:
                    cup.me = row.player_id
                    cup.actor = str(cup.me)
                    if write and row.expires - now < 3 * clock.DAY:
                        conn.execute(
                            t.sessions.update()
                            .where(t.sessions.c.digest == cup.token)
                            .values(expires=now + 7 * clock.DAY)
                        )
                        response.set_cookie(
                            "player_session",
                            request.cookies["player_session"],
                            max_age=604800,
                            httponly=True,
                            samesite="lax",
                            secure=cup.secure,
                        )
                if not row.player_id and row.digest == cup.ops_token:
                    cup.ops = True
        if request.url.path.startswith("/api/ops/"):
            cup.actor = "ops"
            if request.url.path != "/api/ops/login":
                cup.require_ops()
        if write:
            path = request.url.path
            conn.execute(t.limits.delete().where(t.limits.c.at < now - clock.DAY))
            cup.throttle("shared", cup.ip, 300, 10)
            if cup.me and (
                path.startswith("/api/period/")
                or path in ("/api/vote", "/api/draft/pick", "/api/me")
            ):
                cup.throttle(
                    path,
                    cup.me,
                    10 if path == "/api/me" else 5,
                    60 if path == "/api/me" else 2,
                )
            if path in ("/api/invite", "/api/login", "/api/fish/chat"):
                cup.throttle(path, cup.ip, 60 if path == "/api/login" else 30, 60)
        yield cup
        if write:
            cup.save()
            conn.commit()
