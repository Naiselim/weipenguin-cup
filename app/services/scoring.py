"""Pure scoring. Preview and settlement consume exactly the same match events."""

from collections import Counter, defaultdict

TITLES = {
    "daozhen": ("到阵", 1),
    "pozhen": ("破阵", 3),
    "duoguan": ("夺冠", 5),
    "jizhang": ("击掌", 5),
    "yongqi": ("拥泣", -5),
    "shouren": ("手刃", 7),
    "fuzhu": ("伏诛", -7),
    "laoliu": ("老六", 5),
    "cuofu": ("错付", -5),
    "nuofu": ("懦夫", -3),
    "mianzi": ("都给我个面子", -3),
    "tuojiadaikou": ("拖家带口", 1),
    "baobanhunyin": ("包办婚姻", 3),
    "meiyingguo": ("没赢过？", 0),
    "dajiehe": ("世纪特么大和解", 0),
    "yimadangxian": ("一马当先", 3),
    "mashiqianti": ("马失前蹄", -3),
    "heima": ("黑马", 3),
    "xiaciyiding": ("下次一定", -3),
    "linzhentaotao": ("临阵脱逃", -7),
    "fenyoushenme": ("分有什么用？", 7),
    "qiguxiangdang": ("旗鼓相当的对手", 1),
}
TRACKS = ("captain", "pokemon")
BOARDS = ("total", *TRACKS)
MIXED = ("laoliu", "cuofu")
DECIDED = ("done", "forfeit")


def event(period, pid, code, board, match_id=None, peer=None, pick_no=None, source=""):
    key = f"{period}/{pid}/{code}/{match_id}/{peer}/{pick_no}/{source}"
    return {
        "event_key": key,
        "period": period,
        "player_id": pid,
        "code": code,
        "board": board,
        "delta": TITLES[code][1],
        "match_id": match_id,
        "peer": peer,
        "pick_no": pick_no,
    }


def pick_titles(relations, captain, previous, pid, last):
    for r in relations:
        if pid not in (r["a"], r["b"]):
            continue
        peer = r["a"] if pid == r["b"] else r["b"]
        bond = r["kind"] == "bond"
        if peer == captain:
            yield ("tuojiadaikou" if bond else "dajiehe" if last else "nuofu"), peer
        elif peer in previous:
            yield ("baobanhunyin" if bond else "mianzi"), peer


def draft_events(p, relations):
    totals = Counter()
    chosen = defaultdict(list)
    power = {i["player_id"]: i["sp"] for i in p["roster"]}
    for no, pick in enumerate(p["picks"], 1):
        captain = p["captains"][pick["team_id"] - 1]
        pid = pick["player_id"]
        for title, peer in pick_titles(
            relations, captain, chosen[captain], pid, no == 16
        ):
            yield event(p["id"], captain, title, "captain", peer=peer, pick_no=no)
        totals[captain] += power[pid]
        chosen[captain].append(pid)
    for captain, total in totals.items():
        if total * 4 > sum(totals.values()) + 20:
            yield event(p["id"], captain, "meiyingguo", "captain")


def members(p, at=None):
    teams = {i: [c] for i, c in enumerate(p["captains"], 1)}
    for pick in p["picks"]:
        teams[pick["team_id"]].append(pick["player_id"])
    for change in p["changes"]:
        if at is None or change["at"] <= at:
            team = teams[change["team_id"]]
            team.remove(change["out_player_id"])
            if change["in_player_id"]:
                team.append(change["in_player_id"])
    return teams


def games(p):
    for m in p.get("matches", []):
        if m["status"] in DECIDED:
            roster = members(p, m["played_at"])
            yield (
                m,
                roster,
                {
                    pid: team
                    for team in (m["team_a"], m["team_b"])
                    for pid in roster[team]
                },
            )


def match_events(p, relations):
    seen = set()
    # Team strength is fixed at draft completion. Awards follow actual match members.
    power = {i: 0 for i in range(1, 5)}
    scores = {r["player_id"]: r["sp"] for r in p["roster"]}
    for team, pid in enumerate(p["captains"], 1):
        power[team] = scores[pid]
    for pick in p["picks"]:
        power[pick["team_id"]] += scores[pick["player_id"]]
    for m, roster, side in games(p):

        def award(pid, code, peer=None, match=m):
            board = "captain" if pid in p["captains"] else "pokemon"
            return event(p["id"], pid, code, board, match["id"], peer)

        winner = m["winner_team"]
        loser = m["team_b"] if winner == m["team_a"] else m["team_a"]
        deficit = power[loser] - power[winner]
        for pid, team in side.items():
            if pid not in seen:
                yield award(pid, "daozhen")
                seen.add(pid)
            if team == winner:
                yield award(pid, "pozhen")
                if m["stage"] == "final":
                    yield award(pid, "duoguan")
                if pid not in p["captains"]:
                    if deficit >= 10:
                        yield award(pid, "fenyoushenme")
                    elif abs(deficit) <= 5:
                        yield award(pid, "qiguxiangdang")
        for r in relations:
            a, b = r["a"], r["b"]
            if a not in side or b not in side:
                continue
            if r["kind"] == "bond" and side[a] == side[b]:
                code = "jizhang" if side[a] == winner else "yongqi"
                yield award(a, code, b)
                yield award(b, code, a)
            if r["kind"] == "grudge" and side[a] != side[b]:
                for pid, peer in ((a, b), (b, a)):
                    yield award(
                        pid, "shouren" if side[pid] == winner else "fuzhu", peer
                    )
        # First and last are global picks. Skip a replaced player, never an entire other semifinal.
        picks = [
            x["player_id"] for x in p["picks"] if x["player_id"] in roster[x["team_id"]]
        ]
        if picks:
            for pid, win, loss in (
                (picks[0], "yimadangxian", "mashiqianti"),
                (picks[-1], "heima", "xiaciyiding"),
            ):
                if pid in side:
                    yield award(pid, win if side[pid] == winner else loss)


def mixed_events(p, relations, events):
    played = {e["player_id"] for e in events if e["code"] == "daozhen"}
    paid = {(e["player_id"], e["peer"]) for e in events if e["code"] == "laoliu"}
    for r in relations:
        a, b = r["a"], r["b"]
        if r.get("betrayer") and {a, b} <= played:
            x, y = (a, b) if r["betrayer"] == a else (b, a)
            if (x, y) not in paid:
                yield event(p["id"], x, "laoliu", "mixed", peer=y)
                yield event(p["id"], y, "cuofu", "mixed", peer=x)


def board_of(e, captains):
    if e["board"] == "mixed":
        return "captain" if e["player_id"] in captains else "pokemon"
    return e["board"]


def participants(periods, board):
    ids = set()
    for period in periods:
        if board != "pokemon":
            ids.update(period.get("captains", ()))
        if board != "captain":
            ids.update(pick["player_id"] for pick in period.get("picks", ()))
            ids.update(
                change["in_player_id"]
                for change in period.get("changes", ())
                if change["in_player_id"]
            )
    return ids


def ranks(events, board, captains, eligible=()):
    counts = defaultdict(Counter, {pid: Counter() for pid in eligible})
    tracks = defaultdict(Counter)
    for e in events:
        track = board_of(e, captains)
        if board == "total" or track == board:
            counts[e["player_id"]][e["code"]] += 1
            tracks[e["player_id"]][track] += e["delta"]
    rows = []
    for pid, codes in counts.items():
        titles = [
            {"code": k, "name": TITLES[k][0], "count": n, "delta": n * TITLES[k][1]}
            for k, n in codes.items()
        ]
        rows.append(
            {
                "player_id": pid,
                "titles": titles,
                "total": sum(tracks[pid].values()),
                "tracks": {k: tracks[pid][k] for k in TRACKS},
                "positive": sum(max(0, t["delta"]) for t in titles),
                "negative_count": sum(t["count"] for t in titles if t["delta"] < 0),
                "appearances": codes["daozhen"],
                "wins": codes["pozhen"],
            }
        )
    rows.sort(key=lambda row: (-row["total"], row["player_id"]))
    for i, row in enumerate(rows):
        row["rank"] = (
            rows[i - 1]["rank"] if i and row["total"] == rows[i - 1]["total"] else i + 1
        )
    return rows


def movement(before, after, captains, prior_ids=(), current_ids=()):
    changes = []
    board = "total"
    prior = {r["player_id"]: r for r in ranks(before, board, captains, prior_ids)}
    current = ranks(after, board, captains, current_ids)
    for r in current:
        old = prior.get(r["player_id"], {})
        previous = old.get("rank")
        delta = r["total"] - old.get("total", 0)
        if delta or previous != r["rank"]:
            changes.append(
                {
                    "player_id": r["player_id"],
                    "board": board,
                    "rank": r["rank"],
                    "previous": previous,
                    "delta": delta,
                    "total": r["total"],
                    "overtook": bool(
                        previous
                        and previous > 1
                        and r["rank"] == 1
                        and sum(x["rank"] == 1 for x in current) == 1
                    ),
                }
            )
    return changes


def honors(periods, events, captains, final=False):
    last = periods[-1]["id"]
    current = [e for e in events if e["period"] == last and e["code"] not in MIXED]
    awards = []

    def best(title, board, values, positive=False):
        if not values:
            return
        top = max(values.values())
        if positive and not top:
            return
        for key, value in values.items():
            if value == top:
                awards.append(
                    {
                        "name": title,
                        "board": board,
                        "value": value,
                        "players": list(key) if isinstance(key, tuple) else [key],
                    }
                )

    if not final:
        best(
            "领头鹅",
            "total",
            {
                row["player_id"]: row["total"]
                for row in ranks(
                    events, "total", captains, participants(periods, "total")
                )
            },
        )
    for board in TRACKS:
        captain = board == "captain"
        if final:
            title = "传奇话事人" if captain else "宝可梦大师"
        else:
            title = "话事之王" if captain else "最强宝可梦"
        best(
            title,
            board,
            {
                r["player_id"]: r["total"]
                for r in ranks(events, board, captains, participants(periods, board))
            },
        )
        if not final:
            best(
                "当期 MVP",
                board,
                {r["player_id"]: r["total"] for r in ranks(current, board, captains)},
            )
        records = (
            [("宿敌终结者", "shouren"), ("冠军收割机", "duoguan")]
            if final
            else [("复仇者", "shouren")]
        )
        for title, code in records:
            best(
                title,
                board,
                Counter(
                    e["player_id"]
                    for e in (events if final else current)
                    if e["code"] == code and e["board"] == board
                ),
                True,
            )
    if not final:
        for e in current:
            if e["code"] == "duoguan":
                awards.append(
                    {
                        "name": "卫冕冠军",
                        "board": e["board"],
                        "value": 1,
                        "players": [e["player_id"]],
                    }
                )
    else:
        pairs = Counter(
            (e["player_id"], e["peer"])
            for e in events
            if e["code"] == "jizhang" and e["player_id"] < e["peer"]
        )
        best("最强羁绊", "both", pairs, True)
        together = defaultdict(set)
        for p in periods:
            for m, roster, _ in games(p):
                team = m["winner_team"]
                c = p["captains"][team - 1]
                if c in roster[team]:
                    together[c].update(set(roster[team]) - {c})
        best("伯乐", "captain", {pid: len(ids) for pid, ids in together.items()}, True)
    return awards
