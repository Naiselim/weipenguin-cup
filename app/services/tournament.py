"""Season election, period voting and the authoritative draft clock."""

from collections import Counter
from fractions import Fraction

from app import config, rng
from app.services.common import active, candidates, check, finish, public, required
from app.services.scoring import TITLES, draft_events, event, members, pick_titles

GRACE = int(config.cfg("tournament", "grace_ms", default=1500))
TURN = 60_000 + GRACE
ORDER = [1, 2, 3, 4, 4, 3, 2, 1] * 2


def resolve(players):
    names = {p["nickname"]: p["id"] for p in active(players)}
    entries = {
        (p["id"], names[name]): kind
        for p in active(players)
        for kind in ("allies", "rivals")
        for name in p[kind]
        if name in names
    }
    pairs = []
    for (a, b), kind in entries.items():
        other = entries.get((b, a))
        if a >= b or not other:
            continue
        pair = {
            "a": a,
            "b": b,
            "kind": "bond" if kind == other == "allies" else "grudge",
        }
        if kind != other:
            pair["betrayer"] = a if kind == "rivals" else b
        pairs.append(pair)
    return pairs


def seeds(ids, players):
    lots = {pid: rng.random.random() for pid in ids}
    return sorted(ids, key=lambda pid: (players[pid]["mmr"], lots[pid]))


def ranking(s, players, votes, draw=False):
    counts = Counter(pid for choices in votes.values() for pid in choices)
    eligible = {p["id"] for p in candidates(s, players)}
    links = Counter(
        (r["kind"], pid)
        for r in s["relations"]
        if r["a"] in eligible and r["b"] in eligible
        for pid in (r["a"], r["b"])
    )
    rows = [
        {
            "player_id": p["id"],
            "votes": counts[p["id"]],
            "grudges": links["grudge", p["id"]],
            "bonds": links["bond", p["id"]],
            "lot": rng.random.randrange(2**48) if draw else 0,
        }
        for p in candidates(s, players)
    ]
    rows.sort(
        key=lambda r: (
            -r["votes"],
            -r["grudges"],
            -r["bonds"],
            r["lot"],
            r["player_id"],
        )
    )
    for i, r in enumerate(rows):
        r.update(rank=i + 1, elected=draw and i < 4, reserve=draw and 4 <= i < 6)
        if draw and i < 4:
            r["elected_via"] = "main"
            if len(rows) > 4 and rows[4]["votes"] == r["votes"]:
                r["elected_via"] = next(
                    (
                        code
                        for field, code in (("grudges", "grudge"), ("bonds", "bond"))
                        if r[field] > rows[4][field]
                    ),
                    "lot",
                )
    return rows


def elect(cup):
    s = cup.s
    if s["ranking"]:
        return
    check(s["status"] == "captain_vote")
    required(s, cup.players)
    rows = ranking(s, cup.players, cup.votes, True)
    ids = [r["player_id"] for r in rows]
    s.update(
        status="captains_set",
        ranking=rows,
        captains=seeds(ids[:4], cup.players),
        reserves=ids[4:6],
        elected_at=cup.now,
    )
    for row in rows[:4]:
        row["seed_no"] = s["captains"].index(row["player_id"]) + 1


def new_period(s):
    periods = s["periods"]
    check(
        s["status"] in ("captains_set", "ongoing")
        and len(periods) < s["periods_total"]
        and (not periods or periods[-1]["status"] == "settled")
    )
    s["status"] = "ongoing"
    periods.append(
        {
            "id": len(periods) + 1,
            "status": "idle",
            "captains": [],
            "present": [],
            "queue": [],
            "roster": [],
            "actions": {},
            "epoch": 0,
            "changes": [],
            "absent": [],
            "picks": [],
            "no_shows": [],
            "matches": [],
            "choices": [],
            "last_action": None,
        }
    )


def reset(p, status):
    p.update(status=status, epoch=p["epoch"] + 1, actions={})


def seats(s, p):
    """Attendance stays independent of the four seats and the frozen roster."""
    return [pid for pid in s["captains"] + s["reserves"] if pid in p["present"]][:4]


def queue(p):
    # During boarding the underlying order includes frozen slots. Closing discards them.
    return [pid for pid in p["queue"] if pid not in p["captains"]]


def refresh_seats(cup):
    s, p = cup.s, cup.period
    ids = seats(s, p)
    if p["status"] == "closed":
        if set(ids) != set(p["captains"]):
            p["actions"].pop("start-draft", None)
        return
    if set(ids) != set(p["captains"]):
        p["captains"] = (
            s["captains"].copy()
            if set(ids) == set(s["captains"])
            else seeds(ids, cup.players)
        )
        if p["status"] == "boarding" or len(ids) == 4:
            reset(p, "boarding")
    p["absent"] = [pid for pid in s["captains"] if pid not in ids]


def freeze(cup):
    p = cup.period
    p["queue"] = queue(p)
    p["roster"] = [
        {
            k: v
            for k, v in public(cup.players[pid]).items()
            if k in ("player_id", "mmr", "sp")
        }
        for pid in p["captains"] + p["queue"][:16]
    ]


def withdraw(cup, pid, decline):
    s, p = cup.s, cup.period
    check(s["status"] in ("captains_set", "ongoing"))
    check(pid in (s["reserves"] if decline else s["captains"]), "身份已变化，请刷新")
    cup.record(
        [
            event(
                p["id"] if p and p["status"] != "settled" else None,
                pid,
                "linzhentaotao",
                "pokemon",
                source="decline" if decline else "withdraw",
            )
        ]
    )
    s["retired"].append(pid)
    if decline:
        s["reserves"].remove(pid)
    elif not s["reserves"]:
        s["captains"].remove(pid)
        finish(s, cup.now)
        return
    else:
        sub = s["reserves"].pop(0)
        s["captains"] = seeds(
            [i if i != pid else sub for i in s["captains"]], cup.players
        )
        s["substitutions"].append(
            {"out": pid, "player_id": sub, "elected_via": "substitute", "at": cup.now}
        )
    # Once drafting starts the current period remains immutable.
    if p and p["status"] in ("idle", "boarding", "closed"):
        if pid in p["present"]:
            p["present"].remove(pid)
        if p["status"] != "closed":
            p["queue"] = [i for i in p["queue"] if i not in s["captains"]]
        refresh_seats(cup)


def attendance(cup, action, pid):
    s, p = cup.s, cup.period
    check(
        s["status"] == "ongoing" and p and p["status"] in ("idle", "boarding", "closed")
    )
    state = p["status"]
    if action in ("board", "leave"):
        check(pid not in s["captains"] + p["captains"], "话事人不占宝可梦名额", 403)
        check(state == "boarding", "车门尚未打开或已经关闭")
        if action == "board":
            check(pid not in p["queue"], "你已经上车")
            p["queue"].append(pid)
        else:
            check(pid in p["queue"], "你还没有上车")
            p["queue"].remove(pid)
            p["actions"].pop("close", None)
        return
    if action in ("depart", "undepart"):
        check(pid in s["captains"] + s["reserves"], "仅正式和候补话事人可发车", 403)
        if action == "depart":
            check(pid not in p["present"], "你已发车")
            p["present"].append(pid)
        else:
            check(pid in p["present"], "你还未发车")
            p["present"].remove(pid)
            for votes in p["actions"].values():
                if pid in votes:
                    votes.remove(pid)
        refresh_seats(cup)
        return
    check(pid in p["captains"], "仅当期在任话事人可操作", 403)
    check(pid in p["present"], "请先点发车")
    rules = {
        "close": (("boarding",), 4),
        "reopen": (("closed",), 3),
        "clear": (("boarding", "closed"), 2),
        "start-draft": (("closed",), 4),
    }
    check(action in rules, "没有该操作", 404)
    states, threshold = rules[action]
    check(state in states)
    if action in ("close", "start-draft"):
        check(
            len(p["captains"]) == 4
            and set(seats(s, p)) == set(p["captains"])
            and len(queue(p)) >= 16
            and not set(s["captains"]).intersection(queue(p)[:16]),
            "须凑齐 4 位在任话事人和 16 位宝可梦，关门后换席请先重新开门",
        )
    voters = p["actions"].setdefault(action, [])
    check(pid not in voters, "已经确认过了")
    voters.append(pid)
    if len(voters) < threshold:
        return
    if action == "close":
        freeze(cup)
        reset(p, "closed")
    elif action == "reopen":
        p["roster"] = []
        p["queue"] = [i for i in p["queue"] if i not in s["captains"]]
        reset(p, "boarding")
        refresh_seats(cup)
    elif action == "clear":
        p.update(
            captains=[],
            queue=[],
            present=[],
            roster=[],
            absent=[],
            no_shows=[],
        )
        reset(p, "idle")
    else:
        reset(p, "drafting")
        p.update(order=ORDER.copy(), version=0, deadline=cup.now + TURN)


def pairings(p, relations):
    teams = members(p)
    side = {pid: k for k, ids in teams.items() for pid in ids}
    scores = {x["player_id"]: x["sp"] for x in p["roster"]}
    power = {k: sum(scores[i] for i in ids) for k, ids in teams.items()}
    choices = []
    for pairs in (((1, 2), (3, 4)), ((1, 3), (2, 4)), ((1, 4), (2, 3))):
        opp = {i: j for a, b in pairs for i, j in ((a, b), (b, a))}

        def win(i, opp=opp):
            total = power[i] + power[opp[i]]
            return Fraction(power[i], total) if total else Fraction(1, 2)

        value = Fraction()
        for r in relations:
            a, b = side.get(r["a"]), side.get(r["b"])
            if r["kind"] == "grudge" and a and b and a != b:
                value += 1 if opp[a] == b else win(a) * win(b)
        choices.append((value, pairs))
    top = max(v for v, _ in choices)
    tied = [i for i, (v, _) in enumerate(choices) if v == top]
    selected = rng.random.choice(tied)
    p["choices"] = [
        {
            "pairs": pairs,
            "expected": float(v),
            "exact": str(v),
            "selected": i == selected,
            "tied": len(tied) > 1 and i in tied,
        }
        for i, (v, pairs) in enumerate(choices)
    ]
    for i, (a, b) in enumerate((*choices[selected][1], (None, None))):
        p["matches"].append(
            {
                "id": (p["id"] - 1) * 3 + i + 1,
                "stage": ("semi_a", "semi_b", "final")[i],
                "team_a": a,
                "team_b": b,
                "status": "pending",
                "winner_team": None,
                "played_at": None,
            }
        )


def pick(cup, pid, at, auto=False):
    p = cup.period
    check(
        pid in p["queue"][:16] and not any(x["player_id"] == pid for x in p["picks"]),
        "该选手不在可选名单中",
        400,
    )
    team = p["order"][len(p["picks"])]
    p["picks"].append({"team_id": team, "player_id": pid, "auto": auto, "at": at})
    p["version"] += 1
    if len(p["picks"]) == 16:
        p.update(status="drafted", drafted_at=at, deadline=None)
        pairings(p, cup.s["relations"])
        cup.record(list(draft_events(p, cup.s["relations"])))
    else:
        p["deadline"] = at + TURN


def advance(cup):
    p = cup.period
    i = len(p["picks"])
    elapsed = (cup.now - p["deadline"] + TURN - 1) // TURN
    if elapsed <= 0:
        return
    if len(set(p["order"][i:])) == 1:
        at = p["deadline"]
        remaining = set(p["queue"][:16]) - {x["player_id"] for x in p["picks"]}
        scores = {x["player_id"]: x["sp"] for x in p["roster"]}
        for pid in sorted(
            remaining, key=lambda pid: (-scores[pid], cup.players[pid]["nickname"], pid)
        ):
            pick(cup, pid, at, True)
        cup.audit(
            "draft/auto",
            {"period": p["id"], "pick": i + 1, "count": len(remaining)},
            actor="clock",
        )
        return
    # Repeated swaps can revisit a prior permutation. Fast-forward full cycles after a long idle.
    seen = {}
    left = elapsed
    order = p["order"]
    while left:
        key = tuple(order[i:])
        if key in seen:
            left %= seen[key] - left
            if not left:
                break
            seen.clear()
        seen[key] = left
        j = next(j for j in range(i + 1, 16) if order[j] != order[i])
        order[i], order[j] = order[j], order[i]
        left -= 1
    p["version"] += elapsed
    p["deadline"] += elapsed * TURN
    cup.audit(
        "draft/timeout",
        {"period": p["id"], "pick": i + 1, "turns": elapsed, "order": order},
        actor="clock",
    )


def teams_view(p, players):
    if not p or "order" not in p:
        return []
    scores = {x["player_id"]: x["sp"] for x in p["roster"]}
    teams = members(p)
    rows = []
    for i, c in enumerate(p["captains"], 1):
        ids = [x["player_id"] for x in p["picks"] if x["team_id"] == i]
        rows.append(
            {
                "seed_no": i,
                "captain": public(players[c]),
                "picks": [public(players[x]) for x in ids],
                "members": [public(players[x]) for x in teams[i]],
                "sp": sum(scores[x] for x in [c] + ids),
            }
        )
    return rows


def draft_view(cup, me):
    p = cup.period
    if not p or "order" not in p:
        return {
            "status": "idle",
            "pick_no": None,
            "teams": [],
            "pool": [],
            "can_pick": False,
        }
    n = len(p["picks"])
    running = p["status"] == "drafting" and cup.s["status"] == "ongoing"
    team = p["order"][n] if running else None
    captain = p["captains"][team - 1] if team else None
    picked = {x["player_id"]: x["team_id"] for x in p["picks"]}
    previous = [i for i, t in picked.items() if t == team]
    pool = []
    for pid in p["queue"][:16]:
        hints = (
            [
                {"code": k, "name": TITLES[k][0], "delta": TITLES[k][1]}
                for k, _ in pick_titles(
                    cup.s["relations"], captain, previous, pid, n == 15
                )
            ]
            if running and pid not in picked
            else []
        )
        pool.append(
            dict(
                **public(cup.players[pid]),
                picked=pid in picked,
                picked_by=picked.get(pid),
                hints=hints,
            )
        )
    return {
        "status": "running" if running else "done" if n == 16 else "frozen",
        "server_now_ms": cup.now,
        "grace_ms": GRACE,
        "version": p["version"],
        "period": p["id"],
        "pick_no": n + 1 if running else None,
        "round_no": n // 4 + 1 if running else None,
        "current_captain_id": captain,
        "turn_started_at_ms": p["deadline"] - TURN if running else None,
        "turn_void_at_ms": p["deadline"],
        "order": p["order"],
        "teams": teams_view(p, cup.players),
        "pool": pool,
        "can_pick": running and captain == me,
        "my_team_seed": p["captains"].index(me) + 1 if me in p["captains"] else None,
    }
