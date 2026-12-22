from fastapi import HTTPException


def check(ok, message="当前阶段不能进行此操作", status=409, **info):
    if not ok:
        raise HTTPException(status, {"detail": message, **info})


def sp(mmr):
    return (mmr + 50) // 100


def public(p):
    return {
        "player_id": p["id"],
        "nickname": p["nickname"],
        "positions": p["positions"],
        "intro": p["intro"],
        "mmr": p["mmr"],
        "sp": sp(p["mmr"]),
    }


def clean(name):
    return " ".join(name.split())


def valid_mmr(n):
    check(type(n) is int and 1 <= n <= 20000, "天梯分须为 1 到 20000 的整数", 400)
    return n


def fresh_season(total):
    return {
        "status": "signup",
        "periods_total": total,
        "periods": [],
        "captains": [],
        "reserves": [],
        "excluded": [],
        "retired": [],
        "relations": [],
        "ranking": [],
        "registration_closed_at": None,
        "score_lock_at": None,
        "league_url": "",
        "round": 0,
        "ended_at": None,
        "substitutions": [],
    }


def finish(s, now, early=True):
    s.update(status="ended_early" if early else "finished", ended_at=now)


def active(players):
    return [p for p in players.values() if p["anonymized_at"] is None]


def candidates(s, players):
    return [
        p
        for p in active(players)
        if p["willing_captain"]
        and p["id"] not in s["excluded"]
        and p["id"] not in s.get("retired", ())
    ]


def required(s, players):
    need_players = max(0, 20 - len(active(players)))
    need_candidates = max(0, 4 - len(candidates(s, players)))
    check(
        not (need_players or need_candidates),
        f"还差 {need_players} 名报名者、{need_candidates} 位愿意当话事人的选手",
        need_players=need_players,
        need_candidates=need_candidates,
    )
