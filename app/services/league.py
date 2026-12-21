"""Match public OpenDota lineups locally. Never transmit registration details."""

import os

import httpx

from app.services.common import check
from app.services.scoring import members


def match_preview(dota_id, period, match, players):
    check(os.getenv("CUP_PREVIEW") != "1", "本地试玩不连接 OpenDota，请手工录入")
    check(
        dota_id.isascii() and dota_id.isdecimal() and 1 <= len(dota_id) <= 20,
        "请填写数字对局 ID",
        400,
    )
    try:
        response = httpx.get(
            "https://api.opendota.com/api/matches/" + dota_id, timeout=10
        )
        response.raise_for_status()
        data = response.json()
        if (
            str(data["match_id"]) != dota_id
            or type(data["radiant_win"]) is not bool
            or type(data["start_time"]) is not int
            or not isinstance(data["players"], list)
        ):
            raise ValueError
        sides = {
            side: [
                str(row.get("account_id"))
                for row in data["players"]
                if (row["player_slot"] < 128) == side
            ]
            for side in (True, False)
        }
    except (httpx.HTTPError, KeyError, ValueError, TypeError, AttributeError):
        check(False, "OpenDota 暂无可核实的数据，请稍后再试或手工录入", 502)
    league_id = os.getenv("DOTA_LEAGUE_ID", "").strip()
    check(
        not league_id or str(data.get("leagueid")) == league_id,
        "该场不属于配置的 Steam 联赛",
    )
    played_at = data["start_time"] * 1000
    teams = members(period, played_at)
    a, b = match["team_a"], match["team_b"]
    check(a and b, "两队尚未确定")
    codes = {
        team: [players[pid]["steam_friend_code"] for pid in teams[team]]
        for team in (a, b)
    }
    all_codes = codes[a] + codes[b]
    check(
        all(all_codes) and len(set(all_codes)) == len(all_codes),
        "报名信息不完整或好友代码重复，请人工核对",
    )
    radiant = next(
        (
            i
            for i, j in ((a, b), (b, a))
            if sorted(codes[i]) == sorted(sides[True])
            and sorted(codes[j]) == sorted(sides[False])
        ),
        None,
    )
    check(radiant, "公开阵容与实际名单不完全一致，请人工核对")
    winner = radiant if data["radiant_win"] else (b if radiant == a else a)
    return {
        "dota_match_id": dota_id,
        "played_at": played_at,
        "winner_team": winner,
        "league_id": data.get("leagueid"),
        "radiant": radiant,
    }
