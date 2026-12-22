import unittest
from unittest.mock import patch

from app.services.common import sp
from app.services.scoring import (
    TITLES,
    draft_events,
    event,
    honors,
    match_events,
    members,
    mixed_events,
    pick_titles,
    ranks,
)
from app.services.tournament import ORDER, pairings, ranking, resolve


def draft():
    return {
        "id": 1,
        "captains": [1, 2, 3, 4],
        "changes": [],
        "matches": [],
        "roster": [{"player_id": pid, "sp": 50} for pid in range(1, 21)],
        "picks": [
            {"player_id": pid, "team_id": team} for pid, team in enumerate(ORDER, 5)
        ],
    }


def pair(a, b, kind="grudge"):
    return {"a": a, "b": b, "kind": kind}


class Rules(unittest.TestCase):
    def test_sp_and_relations(self):
        self.assertEqual([sp(i) for i in (0, 4849, 4850, 5000)], [0, 48, 49, 50])
        players = {
            i: {
                "id": i,
                "nickname": str(i),
                "allies": [],
                "rivals": [],
                "anonymized_at": None,
            }
            for i in range(1, 7)
        }
        players[1].update(allies=["2", "3"], rivals=["4", "未报名"])
        players[2].update(rivals=["1"])
        players[3].update(allies=["1"])
        self.assertEqual(
            resolve(players),
            [{"a": 1, "b": 2, "kind": "grudge", "betrayer": 2}, pair(1, 3, "bond")],
        )
        players[3]["anonymized_at"] = 1
        self.assertEqual(len(resolve(players)), 1)

    def test_election_criteria(self):
        players = {
            i: {"id": i, "willing_captain": 1, "anonymized_at": None}
            for i in range(1, 7)
        }
        votes = {1: [1, 2, 3]}
        with patch(
            "app.services.tournament.rng.random.randrange", side_effect=range(100)
        ):
            for kind, code in [("grudge", "grudge"), ("bond", "bond"), (None, "lot")]:
                s = {"excluded": [], "relations": [pair(6, 1, kind)] if kind else []}
                result = ranking(s, players, votes, True)
                self.assertEqual(result[3]["elected_via"], code)
                self.assertEqual(result[3]["player_id"], 6 if kind else 4)
                self.assertEqual(sum(r["reserve"] for r in result), 2)
        # Relations involving an excluded or retired candidate are also void
        # for the remaining candidate when they have not yet been resolved.
        s = {
            "excluded": [6],
            "retired": [4],
            "relations": [pair(6, 1, "grudge"), pair(3, 4, "bond")],
        }
        rows = {row["player_id"]: row for row in ranking(s, players, votes)}
        self.assertNotIn(6, rows)
        self.assertNotIn(4, rows)
        self.assertEqual((rows[1]["grudges"], rows[3]["bonds"]), (0, 0))

    def test_bt_fraction(self):
        p = draft()
        pairings(p, [pair(1, 2), pair(5, 1), pair(4, 99)])
        self.assertEqual([x["exact"] for x in p["choices"]], ["1", "1/4", "1/4"])
        self.assertTrue(p["choices"][0]["selected"])
        p = draft()
        pairings(p, [])
        self.assertEqual(sum(x["selected"] for x in p["choices"]), 1)
        self.assertTrue(all(x["tied"] for x in p["choices"]))

    def test_all_draft_titles_and_strict_threshold(self):
        p = draft()
        self.assertEqual(members(p)[1], [1, 5, 12, 13, 20])
        rels = [
            pair(1, 5),
            pair(1, 20),
            pair(1, 12, "bond"),
            pair(5, 13),
            pair(12, 20, "bond"),
        ]
        self.assertEqual(
            list(pick_titles(rels, 1, [5, 12, 13], 20, True)),
            [("dajiehe", 1), ("baobanhunyin", 12)],
        )
        p["roster"][4]["sp"] += 7
        p["roster"][5]["sp"] += 1
        events = list(draft_events(p, rels))
        self.assertEqual(
            [x["code"] for x in events],
            ["nuofu", "tuojiadaikou", "mianzi", "dajiehe", "baobanhunyin"],
        )
        p["roster"][4]["sp"] += 1
        self.assertEqual(list(draft_events(p, rels))[-1]["code"], "meiyingguo")
        self.assertEqual(len(TITLES), 22)

    def test_relations_and_substitution_by_match(self):
        p = draft()
        p["matches"] = [
            {
                "id": 1,
                "stage": "semi_a",
                "team_a": 1,
                "team_b": 2,
                "status": "forfeit",
                "played_at": 100,
                "winner_team": 1,
            },
            {
                "id": 2,
                "stage": "semi_b",
                "team_a": 3,
                "team_b": 4,
                "status": "void",
                "played_at": None,
                "winner_team": None,
            },
            {
                "id": 3,
                "stage": "final",
                "team_a": 1,
                "team_b": 3,
                "status": "done",
                "played_at": 300,
                "winner_team": 3,
            },
        ]
        p["changes"] = [
            {"at": 200, "team_id": 1, "out_player_id": 12, "in_player_id": 21}
        ]
        rels = [pair(1, 2), pair(5, 20, "bond"), pair(6, 12)]
        events = list(match_events(p, rels))

        def codes(pid):
            return [e["code"] for e in events if e["player_id"] == pid]

        self.assertEqual(codes(1), ["daozhen", "pozhen", "shouren"])
        self.assertEqual(codes(2), ["daozhen", "fuzhu"])
        self.assertEqual(
            codes(5),
            [
                "daozhen",
                "pozhen",
                "qiguxiangdang",
                "jizhang",
                "yimadangxian",
                "yongqi",
                "mashiqianti",
            ],
        )
        self.assertEqual(
            codes(20),
            [
                "daozhen",
                "pozhen",
                "qiguxiangdang",
                "jizhang",
                "heima",
                "yongqi",
                "xiaciyiding",
            ],
        )
        self.assertEqual(codes(3), ["daozhen", "pozhen", "duoguan"])
        self.assertEqual(codes(12), ["daozhen", "pozhen", "qiguxiangdang", "shouren"])
        self.assertEqual(codes(21), ["daozhen"])
        self.assertEqual(codes(4), [])

    def test_once_mixed_and_shared_honors(self):
        rels = [{"a": 1, "b": 2, "kind": "grudge", "betrayer": 1}]
        e = [event(1, 1, "daozhen", "captain")]
        self.assertFalse(list(mixed_events({"id": 1}, rels, e)))
        e.append(event(2, 2, "daozhen", "pokemon"))
        mixed = list(mixed_events({"id": 2}, rels, e))
        self.assertEqual([x["delta"] for x in mixed], [5, -5])
        self.assertFalse(list(mixed_events({"id": 3}, rels, e + mixed)))
        e = [event(1, i, "daozhen", "pokemon") for i in (1, 2, 3)] + [
            event(1, 3, "linzhentaotao", "pokemon")
        ]
        self.assertEqual([r["rank"] for r in ranks(e, "pokemon", [])], [1, 1, 3])
        awards = honors([{"id": 1}], e, [])
        self.assertEqual(
            [r["players"] for r in awards if r["name"] == "最强宝可梦"], [[1], [2]]
        )
        self.assertNotIn("复仇者", [r["name"] for r in awards])

    def test_snapshot_sp_bonus_boundaries_and_substitute(self):
        p = draft()
        p["matches"] = [
            {
                "id": 1,
                "stage": "semi_a",
                "team_a": 1,
                "team_b": 2,
                "status": "done",
                "played_at": 100,
                "winner_team": 1,
            }
        ]
        p["changes"] = [
            {"at": 80, "team_id": 1, "out_player_id": 12, "in_player_id": 21}
        ]
        for gap, expected in [
            (10, "fenyoushenme"),
            (9, None),
            (6, None),
            (5, "qiguxiangdang"),
            (-5, "qiguxiangdang"),
            (-10, None),
        ]:
            p["roster"][1]["sp"] = 50 + gap
            bonuses = [
                (e["player_id"], e["code"])
                for e in match_events(p, [])
                if e["code"] in ("qiguxiangdang", "fenyoushenme")
            ]
            self.assertCountEqual(
                bonuses, [(i, expected) for i in (5, 13, 20, 21)] if expected else []
            )

    def test_total_tracks_mixed_and_shared_leader(self):
        entries = [
            event(1, 5, "pozhen", "pokemon"),
            event(2, 5, "daozhen", "captain"),
            event(2, 5, "laoliu", "mixed"),
            event(2, 6, "duoguan", "pokemon"),
            event(2, 6, "daozhen", "pokemon"),
            event(2, 6, "pozhen", "pokemon"),
        ]
        total = ranks(entries, "total", [5])
        self.assertEqual([r["rank"] for r in total], [1, 1])
        self.assertEqual(total[0]["tracks"], {"captain": 6, "pokemon": 3})
        self.assertEqual(
            ranks(entries, "total", [])[0]["tracks"], {"captain": 1, "pokemon": 8}
        )
        awards = honors([{"id": 2}], entries, [5])
        self.assertEqual(
            [a["players"] for a in awards if a["name"] == "领头鹅"], [[5], [6]]
        )
        self.assertEqual(
            [
                a["value"]
                for a in awards
                if a["name"] == "当期 MVP" and a["board"] == "captain"
            ],
            [1],
        )
