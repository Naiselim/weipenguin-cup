from datetime import datetime

from fastapi import APIRouter, Depends
from pydantic import BaseModel, StrictInt

from app import clock
from app.services.common import check, finish, public
from app.services.league import match_preview
from app.services.scoring import (
    BOARDS,
    DECIDED,
    TITLES,
    event,
    games,
    honors,
    match_events,
    members,
    mixed_events,
    movement,
    participants,
    ranks,
)
from app.services.tournament import (
    attendance,
    draft_view,
    pick,
    queue,
    seats,
    teams_view,
)
from app.store import Cup, cup_session

router = APIRouter(prefix="/api")
session = Depends(cup_session, scope="function")


class Pick(BaseModel):
    pick_no: StrictInt
    version: StrictInt
    player_id: StrictInt
    period: StrictInt | None = None


def latest_honors(cup):
    done = [p for p in cup.s["periods"] if p["status"] == "settled"]
    return done[-1]["awards"] if done else []


def badges(awards, pid):
    return [a["name"] for a in awards if pid in a["players"]]


@router.get("/period")
def period(cup: Cup = session):
    p = cup.period
    if not p:
        return {"status": "none"}
    awards = latest_honors(cup)

    def person(pid):
        return dict(**public(cup.players[pid]), honors=badges(awards, pid))

    s = cup.s
    eligible = s["captains"] + s["reserves"]
    pending = p["status"] == "closed" and (
        set(seats(s, p)) != set(p["captains"])
        or bool(set(s["captains"]).intersection(p["queue"][:16]))
    )
    actions = dict(p["actions"], depart=p["present"])
    if p["status"] in ("closed", "drafting", "drafted", "settled"):
        actions["close"] = p["captains"]
    if p["status"] in ("drafting", "drafted", "settled"):
        actions["start-draft"] = p["captains"]
    return {
        "id": p["id"],
        "status": p["status"],
        "epoch": p["epoch"],
        "writable": cup.s["status"] == "ongoing",
        "captains": [
            dict(**person(pid), present=pid in p["present"]) for pid in p["captains"]
        ],
        "attendance": [
            dict(
                **person(pid),
                present=pid in p["present"],
                active=pid in p["captains"],
                reserve=pid in s["reserves"],
                frozen=pid in p["queue"] and pid in p["captains"],
            )
            for pid in eligible
        ]
        if p["status"] in ("idle", "boarding", "closed")
        else [],
        "needs_reopen": pending,
        "queue": [person(pid) for pid in queue(p)],
        "roster": p["roster"],
        "last_action": p["last_action"],
        "counts": {
            **{k: len(v) for k, v in actions.items()},
            "depart": len(set(p["captains"]) & set(p["present"])),
        },
        "actions": actions,
        "my_actions": [k for k, v in actions.items() if cup.me in v],
        "can_board": bool(
            cup.me
            and cup.me not in p["captains"] + s["captains"]
            and p["status"] == "boarding"
            and cup.s["status"] == "ongoing"
        ),
    }


@router.post("/period/{action}")
def act(action: str, body: dict | None = None, cup: Cup = session):
    pid = cup.require()
    p = cup.period
    check(p, "还没有开启本期")
    if body:
        check(
            body.get("period", p["id"]) == p["id"]
            and body.get("epoch", p["epoch"]) == p["epoch"],
            "名单已更新，请刷新",
        )
    detail = {
        "period": p["id"],
        "epoch": p["epoch"],
        "player_id": pid,
        "action": action,
        "at": cup.now,
    }
    attendance(cup, action, pid)
    p["last_action"] = detail
    cup.audit("period/" + action, detail)
    return period(cup)


@router.get("/draft")
def draft(cup: Cup = session):
    view = draft_view(cup, cup.me)
    awards = latest_honors(cup)
    for row in view["pool"] + [team["captain"] for team in view["teams"]]:
        row["honors"] = badges(awards, row["player_id"])
    return view


@router.post("/draft/pick")
def select_player(body: Pick, cup: Cup = session):
    pid = cup.require()
    p = cup.period
    check(
        cup.s["status"] == "ongoing" and p and p["status"] == "drafting",
        "当前不在选人阶段",
    )
    n = len(p["picks"])
    check(
        body.period in (None, p["id"])
        and body.pick_no == n + 1
        and body.version == p["version"],
        "这一手已经变化，请刷新",
        code="stale_version",
    )
    check(pid == p["captains"][p["order"][n] - 1], "请等待自己的回合", 403)
    pick(cup, body.player_id, cup.now)
    cup.audit(
        "draft/pick",
        {
            "period": p["id"],
            "pick_no": n + 1,
            "player_id": body.player_id,
            "version": body.version,
        },
    )
    return draft(cup)


def period_by_id(cup, no):
    check(1 <= no <= len(cup.s["periods"]), "没有该期", 404)
    return cup.s["periods"][no - 1]


@router.get("/bracket")
def bracket(period: int | None = None, cup: Cup = session):
    p = period_by_id(cup, period) if period else cup.period
    if not p:
        return {"status": "none", "teams": [], "matches": [], "choices": []}
    return {
        "period": p["id"],
        "status": p["status"],
        "league_url": cup.s["league_url"],
        "teams": teams_view(p, cup.players),
        "choices": p["choices"],
        "matches": p["matches"],
        "changes": p["changes"],
        "no_shows": p["no_shows"],
    }


def writable(cup, no, allowed=("drafted",)):
    p = period_by_id(cup, no)
    check(
        cup.s["status"] == "ongoing" and p["status"] in allowed and p == cup.period,
        "本期尚未到该阶段或已经结算",
    )
    return p


def played_at(value, m, p, now):
    if value is None:
        check(
            m["played_at"] or not p["changes"],
            "有替补或少打登记，请填写实际开打时间",
            400,
        )
        return m["played_at"] or now
    if isinstance(value, str):
        try:
            date = datetime.fromisoformat(value)
            check(date.tzinfo, "时间须带时区", 400)
            value = int(date.timestamp() * 1000)
        except (ValueError, OverflowError, OSError):
            check(False, "开打时间格式有误", 400)
    check(
        type(value) is int and p["drafted_at"] - 7 * clock.DAY <= value <= now + 300000,
        "开打时间超出本期范围",
        400,
    )
    return value


@router.get("/ops/matches/{mid}/preview")
def preview(mid: int, dota_match_id: str, cup: Cup = session):
    p = writable(cup, (mid - 1) // 3 + 1)
    match = p["matches"][(mid - 1) % 3]
    players = cup.players
    cup.conn.rollback()
    result = match_preview(dota_match_id, p, match, players)
    played_at(result["played_at"], match, p, cup.now)
    return result


@router.post("/ops/matches/{mid}/result")
def result(mid: int, body: dict, cup: Cup = session):
    p = writable(cup, (mid - 1) // 3 + 1)
    i = (mid - 1) % 3
    m = p["matches"][i]
    final = p["matches"][2]
    status = body.get("status", "done")
    check(status in ("pending", "void", *DECIDED), "未知赛果", 400)
    check(i == 2 or final["status"] == "pending", "请先将决赛恢复为待赛")
    winner = at = None
    if i == 2 and status != "pending":
        check(m["team_a"] and m["team_b"], "请先录入两场半决赛")
    if status in DECIDED:
        winner = body.get("winner_team")
        check(
            type(winner) is int and winner in (m["team_a"], m["team_b"]),
            "胜者须为本场参赛队伍",
            400,
        )
        at = played_at(body.get("played_at"), m, p, cup.now)
    dota = str(body.get("dota_match_id") or "")
    check(
        not dota or (dota.isdecimal() and len(dota) <= 20), "Dota 对局 ID 应为数字", 400
    )
    check(
        not dota
        or not any(
            x["id"] != mid and x.get("dota_match_id") == dota
            for period in cup.s["periods"]
            for x in period["matches"]
        ),
        "这场 Dota 对局已关联其他赛果",
    )
    old = m.copy()
    m.update(
        status=status,
        winner_team=winner,
        played_at=at,
        dota_match_id=dota,
        score_a=int(winner == m["team_a"]) if winner else None,
        score_b=int(winner == m["team_b"]) if winner else None,
    )
    if i < 2:
        final["team_a" if i == 0 else "team_b"] = winner
    cup.audit("result", {"old": old, "new": m, "note": str(body.get("note", ""))[:300]})
    return m


@router.post("/ops/periods/{no}/roster-change")
def change(no: int, body: dict, cup: Cup = session):
    p = writable(cup, no)
    team, out, sub = (
        body.get("team_id"),
        body.get("out_player_id"),
        body.get("in_player_id"),
    )
    kind = body.get("kind")
    current = members(p)
    check(
        type(team) is int
        and team in current
        and type(out) is int
        and out in current[team],
        "选手不在这支队伍",
        400,
    )
    check(
        any(
            m["status"] not in DECIDED and team in (m["team_a"], m["team_b"])
            for m in p["matches"]
        ),
        "该队没有待赛场次",
    )
    if kind == "substitute":
        used = {r["player_id"] for r in p["roster"]} | {
            r["in_player_id"] for r in p["changes"]
        }
        check(
            type(sub) is int
            and sub in cup.players
            and not cup.players[sub]["anonymized_at"]
            and sub not in used
            and sub not in p["absent"],
            "替补须为本期未参赛的有效报名者",
            400,
        )
    else:
        check(
            kind == "less_one" and sub is None,
            "少打须逐人登记，不能同时指定替补",
            400,
        )
    row = {
        "kind": kind,
        "team_id": team,
        "out_player_id": out,
        "in_player_id": sub,
        "at": cup.now,
    }
    # One millisecond distinguishes changes submitted in the same tick as a result.
    row["at"] = max(
        [cup.now]
        + [
            m["played_at"] + 1
            for m in p["matches"]
            if m["played_at"] and team in (m["team_a"], m["team_b"])
        ]
    )
    p["changes"].append(row)
    cup.audit(
        "roster-change", dict(period=no, **row, note=str(body.get("note", ""))[:300])
    )
    return row


@router.post("/ops/periods/{no}/no-show")
def no_show(no: int, body: dict, cup: Cup = session):
    p = writable(cup, no, ("closed", "drafting", "drafted"))
    pid = body.get("player_id")
    ids = {r["player_id"] for r in p["roster"]} | {
        r["in_player_id"] for r in p["changes"]
    }
    check(type(pid) is int and pid in ids, "选手不在本期名单", 400)
    check(pid not in p["no_shows"], "已经登记过")
    p["no_shows"].append(pid)
    penalty = pid in p["captains"] and p["status"] != "closed"
    if penalty:
        cup.record([event(no, pid, "linzhentaotao", "captain", source="no-show")])
    cup.audit(
        "no-show",
        {
            "period": no,
            "player_id": pid,
            "penalty": penalty,
            "note": str(body.get("note", ""))[:300],
        },
    )
    return {"penalty": penalty, "tea": 19 if penalty else 9}


@router.post("/ops/periods/{no}/settle")
def settle(no: int, body: dict | None = None, cup: Cup = session):
    p = period_by_id(cup, no)
    if p["status"] == "settled":
        return p["snapshot"]
    writable(cup, no)
    check(
        len(p["matches"]) == 3
        and all(m["status"] in DECIDED and m["winner_team"] for m in p["matches"]),
        "请先录完 3 场有效赛果，作废场须重赛",
    )
    events = list(match_events(p, cup.s["relations"]))
    events += list(mixed_events(p, cup.s["relations"], cup.ledger + events))
    final = p["matches"][-1]
    champion_members = members(p, final["played_at"])[final["winner_team"]]
    summary = {
        "period": no,
        "matches": [dict(m) for m in p["matches"]],
        "champion": final["winner_team"],
        "champion_members": list(champion_members),
        "member_counts": [len(side) for _, _, side in games(p)],
        "events": len(events),
        "confirmed": False,
    }
    if not body or body.get("confirm") is not True:
        return summary
    summary["confirmed"] = True
    cup.record(events)
    s = cup.s
    p.update(status="settled", settled_at=cup.now)
    awards = honors(s["periods"], cup.ledger, p["captains"])
    p["awards"] = awards
    snapshot_captains = s["captains"].copy()
    eligible = {
        board: sorted(participants(s["periods"][:no], board)) for board in BOARDS
    }
    official_ledger = [dict(row) for row in cup.ledger]
    # Freeze the exact official events, attribution inputs and derived standings.
    # The snapshot is self-contained: ranks(ledger, board, captains, eligible)
    # reproduces each saved board even after later periods or captain changes.
    summary.update(
        settled_at=cup.now,
        ledger=official_ledger,
        captains=snapshot_captains,
        eligible=eligible,
        standings={
            board: ranks(official_ledger, board, snapshot_captains, eligible[board])
            for board in BOARDS
        },
        awards=awards,
    )
    p["snapshot"] = summary
    if no == s["periods_total"]:
        finish(s, cup.now, early=False)
        s["hall"] = honors(s["periods"], cup.ledger, s["captains"], True)
    cup.audit(
        "settle",
        {"period": no, "champion": final["winner_team"], "events": len(events)},
    )
    return summary


def with_names(cup, rows):
    return [
        dict(**row, nickname=cup.players[row["player_id"]]["nickname"]) for row in rows
    ]


def filtered(cup, period):
    if period == "all":
        return cup.s["periods"]
    check(period.isdecimal() and len(period) <= 3, "期次不正确", 400)
    return [period_by_id(cup, int(period))]


@router.get("/standings")
def standings(
    board: str = "total",
    period: str = "all",
    official: bool = False,
    cup: Cup = session,
):
    check(board in BOARDS, "榜单类型不正确", 400)
    periods = filtered(cup, period)
    if official:
        periods = [p for p in periods if p["status"] == "settled"]
    ids = {p["id"] for p in periods}
    captains = (
        periods[-1]["captains"]
        if periods and (period != "all" or periods[-1]["status"] != "settled")
        else cup.s["captains"]
    )
    events = [
        e
        for e in cup.ledger
        if e["period"] in ids or e["period"] is None or e["board"] == "mixed"
    ]
    matches = {}
    tentative = False
    for p in periods:
        if p["status"] == "drafted" and cup.s["status"] == "ongoing":
            preview = list(match_events(p, cup.s["relations"]))
            pending_mixed = list(
                mixed_events(p, cup.s["relations"], cup.ledger + preview)
            )
            tentative = bool(preview or pending_mixed)
            events += preview + pending_mixed
        if p["status"] == "settled" or tentative:
            for m, roster, side in games(p):
                for pid in side:
                    if board == "total" or (pid in p["captains"]) == (
                        board == "captain"
                    ):
                        matches[pid] = matches.get(pid, 0) + 1
    eligible = participants(periods, board)
    if period == "all" and not official and board != "pokemon":
        eligible.update(cup.s["captains"])
    rows = with_names(cup, ranks(events, board, captains, eligible))
    awards = periods[-1].get("awards", latest_honors(cup)) if periods else []
    for row in rows:
        row.update(
            games=matches.get(row["player_id"], 0),
            honors=badges(awards, row["player_id"]),
        )
    rows.sort(key=lambda row: (row["rank"], row["nickname"]))
    return {"board": board, "period": period, "rows": rows, "tentative": tentative}


@router.get("/reports/{mid}")
def report(mid: int, cup: Cup = session):
    p = period_by_id(cup, (mid - 1) // 3 + 1)
    check(
        p["matches"] and p["matches"][(mid - 1) % 3]["status"] in DECIDED,
        "该场尚无有效赛果",
        404,
    )
    m = p["matches"][(mid - 1) % 3]
    events = list(match_events(p, cup.s["relations"]))
    before = [
        e
        for e in cup.ledger
        if e["period"] is None
        or e["period"] < p["id"]
        or (e["period"] == p["id"] and not e["match_id"] and e["board"] != "mixed")
    ]
    before += [e for e in events if e["match_id"] < mid]
    now = [e for e in events if e["match_id"] == mid]
    details = [
        {
            "player_id": e["player_id"],
            "name": TITLES[e["code"]][0],
            "delta": e["delta"],
            "board": e["board"],
            "peer": cup.players[e["peer"]]["nickname"] if e["peer"] else None,
        }
        for e in now
    ]
    upcoming = next(
        (x for x in p["matches"] if x["id"] > mid and x["team_a"] and x["team_b"]), None
    )
    eligible = participants(cup.s["periods"][: p["id"]], "total")
    return {
        "period": p["id"],
        "match": m,
        "status": "official" if p["status"] == "settled" else "tentative",
        "events": with_names(cup, details),
        "next_match": upcoming,
        "changes": with_names(
            cup, movement(before, before + now, p["captains"], eligible, eligible)
        ),
    }


@router.get("/honors")
def honor_board(period: str = "all", cup: Cup = session):
    def named(items):
        return [
            dict(**x, names=[cup.players[pid]["nickname"] for pid in x["players"]])
            for x in items
        ]

    history = []
    for p in filtered(cup, period):
        if p["status"] != "settled":
            continue
        before = [e for e in cup.ledger if e["period"] is None or e["period"] < p["id"]]
        after = before + [e for e in cup.ledger if e["period"] == p["id"]]
        champion = p["snapshot"]["champion"]
        roster_ids = p["snapshot"].get("champion_members")
        if roster_ids is None:
            final = next(m for m in p["matches"] if m["stage"] == "final")
            roster_ids = members(p, final["played_at"])[champion]
        history.append(
            {
                "period": p["id"],
                "champion": champion,
                "champion_team": [
                    public(cup.players[pid]) for pid in roster_ids
                ],
                "awards": named(p["awards"]),
                "changes": with_names(
                    cup,
                    movement(
                        before,
                        after,
                        p["captains"],
                        participants(cup.s["periods"][: p["id"] - 1], "total"),
                        participants(cup.s["periods"][: p["id"]], "total"),
                    ),
                ),
            }
        )
    return {
        "status": cup.s["status"],
        "history": history,
        "hall": named(cup.s.get("hall", [])),
    }


@router.get("/grudges")
def grudges(cup: Cup = session):
    out = {"grudges": [], "bonds": []}
    settled = [p for p in cup.s["periods"] if p["status"] == "settled"]
    for r in cup.s["relations"]:
        a, b = r["a"], r["b"]
        records = []
        for p in settled:
            for m, _, side in games(p):
                if (
                    a in side
                    and b in side
                    and (side[a] == side[b]) == (r["kind"] == "bond")
                ):
                    records.append(
                        {
                            "period": p["id"],
                            "match_id": m["id"],
                            "winners": [
                                pid for pid in (a, b) if side[pid] == m["winner_team"]
                            ],
                        }
                    )
        out[r["kind"] + "s"].append(
            {
                "a": a,
                "b": b,
                "names": [cup.players[i]["nickname"] for i in (a, b)],
                "records": records,
                "count": len(records),
                "periods": len(settled),
            }
        )
    return out
