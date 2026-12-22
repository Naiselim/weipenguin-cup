import os
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

import psycopg
from fastapi.testclient import TestClient
from psycopg import sql
from sqlalchemy import func, select
from sqlalchemy.engine import make_url

from app import clock, config, db
from app import schema as t
from app.main import app
from app.routers.pages import password_hash
from app.services.scoring import BOARDS, ranks
from app.store import digest


def profile(i, **updates):
    return {
        "nickname": f"选手{i}",
        "password": "test-user",
        "positions": [1, 4],
        "mmr": 3000 + i * 100,
        "steam_friend_code": str(98560000 + i),
        "willing_captain": i <= 6,
        **updates,
    }


class CupTest(unittest.TestCase):
    def setUp(self):
        self.now = 1_800_000_000_000
        self.enterContext(patch.object(clock, "now_ms", lambda: self.now))
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.enterContext(patch.object(config, "DB_PATH", Path(tmp.name) / "cup.db"))
        self.enterContext(patch.object(config, "INVITE_CODE", ""))
        url = ""
        postgres = os.getenv("TEST_POSTGRES_URL")
        if postgres:
            schema = "cup_test_" + uuid4().hex
            admin = self.enterContext(psycopg.connect(postgres, autocommit=True))
            admin.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema)))
            self.addCleanup(
                admin.execute,
                sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(schema)),
            )
            url = (
                make_url(postgres)
                .update_query_dict({"options": "-csearch_path=" + schema})
                .render_as_string(hide_password=False)
            )
        self.enterContext(
            patch.dict(
                os.environ,
                {
                    "DATABASE_URL": url,
                    "VERCEL": "",
                    "OPS_PASSWORD": "test-only-password",
                    "VISION_API_KEY": "",
                    "FISH_API_KEY": "",
                    "FISH_PROVIDER": "",
                },
            )
        )
        db.engine.cache_clear()
        self.addCleanup(db.engine.cache_clear)
        self.addCleanup(db.engine().dispose)
        db.init_db()
        self.c = self.enterContext(TestClient(app))
        self.ops = TestClient(app)
        self.assertEqual(
            self.ops.post(
                "/api/ops/login", json={"password": "test-only-password"}
            ).status_code,
            200,
        )
        self.people = {}

    def seed(self, count=24, volunteers=6):
        password = password_hash("test-password")
        with db.engine().begin() as conn:
            for i in range(1, count + 1):
                data = profile(i)
                data.pop("password")
                data.update(
                    password_hash=password,
                    willing_captain=int(i <= volunteers),
                    intro="",
                    allies=["选手8"] if i == 7 else [],
                    rivals=["选手7"] if i == 8 else [],
                    created_at=self.now,
                )
                conn.execute(t.players.insert().values(**data))
                token = uuid4().hex
                conn.execute(
                    t.sessions.insert().values(
                        player_id=i,
                        digest=digest(token),
                        expires=self.now + 7 * clock.DAY,
                    )
                )
                self.people[i] = TestClient(app, cookies={"player_session": token})

    def success(self, r):
        self.assertEqual(r.status_code, 200, r.text[:300])
        return r.json()

    def op(self, path, **data):
        return self.success(self.ops.post("/api/ops/" + path, json=data))

    def elect(self):
        self.seed()
        for path in ("close-registration", "lock-score", "vote/open"):
            self.op("season/" + path)
        for i, ids in enumerate(([1, 2, 3, 4], [1, 2, 3, 4], [5]), 1):
            self.success(self.people[i].put("/api/vote", json={"candidate_ids": ids}))
        result = self.op("season/vote/close")
        self.assertEqual(result["captains"], [1, 2, 3, 4])
        self.assertEqual(result["ranking"], self.op("season/vote/close")["ranking"])

    def act(self, i, path):
        return self.success(self.people[i].post("/api/period/" + path))

    def all_act(self, path, ids=(1, 2, 3, 4)):
        with ThreadPoolExecutor(max_workers=4) as workers:
            list(workers.map(lambda i: self.act(i, path), ids))
        return self.success(self.c.get("/api/period"))

    def start(self):
        self.op("periods/open")
        self.assertEqual(self.all_act("depart")["status"], "boarding")
        for i in range(5, 21):
            self.act(i, "board")
        self.assertEqual(len(self.all_act("close")["roster"]), 20)
        self.assertEqual(self.all_act("start-draft")["status"], "drafting")
        return self.success(self.c.get("/api/draft"))

    def choose(self, view):
        self.now += 1000
        payload = {
            "pick_no": view["pick_no"],
            "version": view["version"],
            "player_id": view["pick_no"] + 4,
        }
        return self.success(
            self.people[view["current_captain_id"]].post(
                "/api/draft/pick", json=payload
            )
        )

    def test_signup_session_and_privacy(self):
        for data in (
            {"mmr": 0},
            {"mmr": "5000"},
            {"positions": []},
            {"password": "short"},
            {"allies": ["选手1"]},
            {"rivals": ["a", "b", "c"]},
            {"rivals": ["a"], "allies": ["a"]},
        ):
            self.assertEqual(
                self.c.post("/api/signup", json=profile(1, **data)).status_code, 400
            )
        r = self.c.post("/api/signup", json=profile(1, allies=["未报名者"]))
        self.assertIn("HttpOnly", r.headers["set-cookie"])
        self.assertEqual(self.c.get("/api/me").json()["allies"], ["未报名者"])
        self.assertFalse(self.c.get("/api/scoreboard").json()["published"])
        self.assertEqual(self.c.get("/api/vote").json()["candidates"], [])
        self.success(self.c.put("/api/me", json=profile(1, password="new-password")))
        self.success(self.c.post("/api/logout"))
        self.assertEqual(self.c.post("/api/login", json=profile(1)).status_code, 401)
        self.success(
            self.c.post("/api/login", json=profile(1, password="new-password"))
        )
        self.assertEqual(self.c.get("/api/ops/state").status_code, 401)
        self.assertNotIn("password", self.ops.get("/api/ops/state").text)
        self.op("players/1/reset-password", new_password="reset-password")
        self.assertEqual(self.c.get("/api/me").status_code, 401)
        self.assertEqual(self.c.get("/api/health").json(), {"ok": True})

    def test_threshold_and_reopen(self):
        self.seed(19, 3)
        r = self.ops.post("/api/ops/season/close-registration")
        self.assertEqual(r.status_code, 409)
        self.assertEqual(
            (r.json()["need_players"], r.json()["need_candidates"]), (1, 1)
        )
        self.success(self.c.post("/api/signup", json=profile(20, willing_captain=True)))
        self.op("season/close-registration")
        self.assertEqual(self.c.put("/api/me", json=profile(20)).status_code, 409)
        self.op("players/20/delete", reason="核实", mode="anonymize")
        self.op("season/lock-score")
        self.assertEqual(self.ops.post("/api/ops/season/vote/open").status_code, 409)
        self.op("season/reopen-registration")
        self.assertEqual(self.c.get("/api/home").json()["player_count"], 19)
        self.assertEqual(self.c.post("/api/signup", json=profile(20)).status_code, 409)

    def test_review_and_auto_lock(self):
        self.seed()
        close = self.op("season/close-registration")
        a, b = self.people[1], self.people[2]
        self.assertNotIn("steam_friend_code", self.c.get("/api/scoreboard").text)
        self.assertNotIn("rivals", self.c.get("/api/scoreboard").text)
        args = {
            "data": {"target_player_id": 2},
            "files": {"image": ("proof.png", b"\x89PNG\r\n\x1a\nabc", "image/png")},
        }
        with patch(
            "app.routers.reviews.vision",
            return_value={"nickname": "选手2", "mmr": 4850, "confidence": 0.98},
        ):
            r = self.success(a.post("/api/score-disputes", **args))
        self.assertEqual(r["status"], "pending_confirm")
        self.assertEqual(b.get("/api/me").json()["mmr"], 3200)
        self.assertEqual(a.post("/api/score-disputes", **args).status_code, 409)
        self.assertEqual(
            a.post("/api/score-disputes/1/appeal", data={"note": "x"}).status_code, 403
        )
        self.success(b.post("/api/score-disputes/1/appeal", data={"note": "复核"}))
        self.assertEqual(self.c.get("/api/evidence/1").status_code, 404)
        self.assertEqual(self.ops.get("/api/ops/evidence/1").status_code, 200)
        self.op("score-disputes/1/resolve", decision="correct", reason="确认", mmr=4850)
        self.assertEqual(b.get("/api/me").json()["sp"], 49)
        report = self.success(
            a.post(
                "/api/player-reports",
                data={"target_player_id": 2, "kind": "smurf", "note": "调查"},
            )
        )
        mine = b.get("/api/scoreboard").json()["cases"][-1]
        self.assertNotIn("author", mine)
        self.assertNotIn("调查", self.c.get("/api/scoreboard").text)
        path = f"/api/player-reports/{report['id']}/statement"
        self.success(b.post(path, data={"note": "说明"}))
        self.assertEqual(b.post(path, data={"note": "说明"}).status_code, 409)
        self.op("season/extend-score-lock", minutes=30, reason="复核")
        self.now = close["score_lock_at"]
        self.success(
            self.ops.post("/api/ops/login", json={"password": "test-only-password"})
        )
        self.assertEqual(
            a.post(
                "/api/player-reports",
                data={"target_player_id": 3, "kind": "other", "note": "x"},
            ).status_code,
            409,
        )
        self.op("player-reports/2/resolve", decision="dismiss", reason="已核实")
        self.now += 30 * 60000
        self.assertEqual(
            self.ops.post(
                "/api/ops/season/score-correct",
                json={"player_id": 2, "mmr": 5000, "reason": "x"},
            ).status_code,
            409,
        )
        self.assertEqual(self.c.get("/api/home").json()["status"], "score_locked")
        self.now += 7 * clock.DAY
        self.c.get("/api/home")
        with db.engine().connect() as conn:
            self.assertEqual(
                conn.scalar(select(func.count()).select_from(t.evidence)), 0
            )

    def test_vote_and_reserves(self):
        self.elect()
        self.op("periods/open")
        self.assertEqual(self.ops.post("/api/period/depart").status_code, 401)
        self.act(1, "depart")
        self.act(1, "undepart")
        self.all_act("depart")
        for i in range(5, 22):
            self.act(i, "board")
        closed = self.all_act("close")
        self.act(1, "undepart")
        r = self.act(5, "depart")
        self.assertEqual(r["roster"], closed["roster"])
        self.assertTrue(r["needs_reopen"])
        self.assertEqual(
            self.people[2].post("/api/period/start-draft").status_code, 409
        )
        self.assertEqual(self.people[5].post("/api/period/reopen").status_code, 403)
        r = self.all_act("reopen", (2, 3, 4))
        self.assertEqual(r["status"], "boarding")
        self.assertEqual([p["player_id"] for p in r["captains"]], [2, 3, 4, 5])
        self.assertEqual(r["queue"][15]["player_id"], 21)
        self.assertEqual(self.people[1].post("/api/period/board").status_code, 403)
        self.act(2, "close")
        r = self.act(1, "depart")
        self.assertEqual(r["queue"][0]["player_id"], 5)
        self.assertEqual(r["queue"][16]["player_id"], 21)
        self.assertNotIn("close", r["actions"])
        cleared = self.all_act("clear", (2, 4))
        self.assertEqual(cleared["queue"], [])
        self.assertEqual(cleared["status"], "idle")
        self.op("season/captains/1/withdraw", reason="退出")
        self.op("season/captains/6/decline", reason="拒绝")
        self.assertEqual(
            self.op("season/captains/2/withdraw", reason="退出")["status"],
            "ended_early",
        )
        self.assertEqual(
            self.c.get("/api/standings?board=pokemon").json()["rows"][0]["total"], -7
        )

    def test_clock_stale_and_concurrent_pick(self):
        self.elect()
        v = self.start()
        self.assertEqual(v["order"], [1, 2, 3, 4, 4, 3, 2, 1] * 2)
        self.now = v["turn_void_at_ms"]
        body = {"version": 0, "pick_no": 1, "player_id": 5}
        self.assertEqual(
            self.people[2].post("/api/draft/pick", json=body).status_code, 403
        )
        with ThreadPoolExecutor(max_workers=2) as workers:
            codes = list(
                workers.map(
                    lambda _: (
                        self.people[1].post("/api/draft/pick", json=body).status_code
                    ),
                    range(2),
                )
            )
        self.assertEqual(sorted(codes), [200, 409])
        v = self.c.get("/api/draft").json()
        for _ in range(2):
            v = self.choose(v)
        self.now = v["turn_void_at_ms"] + 1
        v = self.c.get("/api/draft").json()
        self.assertEqual(v["order"][3:6], [3, 4, 4])
        self.now += 61500 * 8
        v = self.c.get("/api/draft").json()
        self.assertEqual(v["version"], 12)
        while v["pick_no"] != 16:
            v = self.choose(v)
        self.now = v["turn_void_at_ms"] + 1
        v = self.c.get("/api/draft").json()
        self.assertEqual(v["status"], "done")
        self.assertTrue(all(len(team["picks"]) == 4 for team in v["teams"]))

    def test_four_periods_and_idempotent_reports(self):
        self.elect()
        for no in range(1, 5):
            self.now += 60000
            v = self.start()
            for _ in range(16):
                v = self.choose(v)
            bracket = self.c.get("/api/bracket").json()
            self.assertEqual(len(bracket["choices"]), 3)
            a, b, final = bracket["matches"]
            path = f"periods/{no}/settle"
            self.assertEqual(self.ops.post("/api/ops/" + path).status_code, 409)
            self.op(f"matches/{a['id']}/result", winner_team=a["team_a"])
            self.assertTrue(self.c.get("/api/standings").json()["tentative"])
            self.assertEqual(
                self.c.get(f"/api/reports/{a['id']}").json()["status"], "tentative"
            )
            self.op(f"matches/{b['id']}/result", winner_team=b["team_a"])
            self.op(f"matches/{final['id']}/result", winner_team=a["team_a"])
            self.assertFalse(self.op(path)["confirmed"])
            settled = self.op(path, confirm=True)
            self.assertEqual(settled, self.op(path, confirm=True))
            self.assertEqual(settled["captains"], [1, 2, 3, 4])
            self.assertEqual(len(settled["champion_members"]), 5)
            for board in BOARDS:
                replayed = ranks(
                    settled["ledger"],
                    board,
                    settled["captains"],
                    settled["eligible"][board],
                )
                self.assertEqual(replayed, settled["standings"][board])
            self.assertEqual(
                self.ops.post(
                    f"/api/ops/matches/{a['id']}/result", json={"status": "void"}
                ).status_code,
                409,
            )
            self.assertFalse(self.c.get("/api/standings").json()["tentative"])
            self.assertEqual(
                self.c.get("/api/standings?period=" + str(no)).json()["rows"][0][
                    "total"
                ],
                20,
            )
            total = self.c.get("/api/standings").json()
            self.assertEqual(total["board"], "total")
            self.assertTrue(
                all(r["total"] == sum(r["tracks"].values()) for r in total["rows"])
            )
            self.assertTrue(
                all(
                    r["board"] == "total"
                    for r in self.c.get(f"/api/reports/{a['id']}").json()["changes"]
                )
            )
            self.assertIn("领头鹅", self.c.get("/api/honors").text)
        self.assertEqual(self.c.get("/api/home").json()["status"], "finished")
        self.assertTrue(self.c.get("/api/honors").json()["hall"])
        history = self.c.get("/api/honors").json()["history"]
        self.assertEqual([len(item["champion_team"]) for item in history], [5, 5, 5, 5])
        # A once-per-season mixed award paid in period 1 stays visible when
        # filtering any single period, without being counted twice.
        for no in range(1, 5):
            rows = self.c.get(f"/api/standings?board=total&period={no}").json()["rows"]
            player = next(row for row in rows if row["player_id"] == 8)
            mixed = [title for title in player["titles"] if title["code"] == "laoliu"]
            self.assertEqual([title["count"] for title in mixed], [1])
        with db.engine().connect() as conn:
            self.assertEqual(
                conn.scalar(
                    select(func.count())
                    .select_from(t.ledger)
                    .where(t.ledger.c.code == "laoliu")
                ),
                1,
            )
        self.op("players/8/delete", mode="anonymize", reason="本人申请")
        self.assertNotIn("选手8", self.c.get("/api/standings?board=pokemon").text)
        self.assertEqual(self.people[8].get("/api/me").status_code, 401)

    def test_validated_votes_and_limit(self):
        self.seed()
        for path in ("close-registration", "lock-score", "vote/open"):
            self.op("season/" + path)
        self.assertEqual(
            self.c.put("/api/vote", json={"candidate_ids": [1]}).status_code, 401
        )
        a = self.people[1]
        for ids in ([1, 1], [1, 2, 3, 4, 5], [7]):
            self.assertEqual(
                a.put("/api/vote", json={"candidate_ids": ids}).status_code, 400
            )
        for ids in ([1], [1, 2], [], [4], [6]):
            self.success(a.put("/api/vote", json={"candidate_ids": ids}))
            self.assertEqual(a.get("/api/vote").json()["my_votes"], ids)
        self.assertEqual(
            a.put("/api/vote", json={"candidate_ids": []}).status_code, 429
        )
        self.assertEqual(
            self.c.get("/api/vote").json()["candidates"][0]["player_id"], 6
        )

    def test_late_roster_change_and_corrections(self):
        self.elect()
        v = self.start()
        for _ in range(16):
            v = self.choose(v)
        match = self.c.get("/api/bracket").json()["matches"][0]
        other = match["team_b"]
        self.op("matches/1/result", winner_team=other)
        self.op("matches/1/result", status="void")
        self.assertEqual(self.c.get("/api/reports/1").status_code, 404)
        self.assertIsNone(self.c.get("/api/bracket").json()["matches"][-1]["team_a"])
        self.op("matches/1/result", winner_team=1)
        self.op("periods/1/no-show", player_id=1)
        self.assertEqual(
            self.ops.post(
                "/api/ops/periods/1/no-show", json={"player_id": 1}
            ).status_code,
            409,
        )
        self.now += 1000
        self.op(
            "periods/1/roster-change",
            team_id=1,
            out_player_id=12,
            in_player_id=21,
            kind="substitute",
        )
        self.now += 2000
        b = self.c.get("/api/bracket").json()["matches"][1]
        self.op("matches/2/result", winner_team=b["team_a"], played_at=self.now)
        self.assertEqual(
            self.ops.post(
                "/api/ops/matches/3/result", json={"winner_team": 1}
            ).status_code,
            400,
        )
        self.op("matches/3/result", winner_team=1, played_at=self.now)
        self.assertEqual(
            self.ops.post(
                "/api/ops/matches/1/result", json={"winner_team": other}
            ).status_code,
            409,
        )
        self.op("periods/1/settle", confirm=True)
        totals = {
            r["player_id"]: r["total"]
            for r in self.c.get("/api/standings?board=pokemon").json()["rows"]
        }
        self.assertNotIn(1, totals)
        self.assertEqual((totals[12], totals[21]), (5, 10))
        captain = next(
            r
            for r in self.c.get("/api/standings?board=captain").json()["rows"]
            if r["player_id"] == 1
        )
        self.assertEqual(captain["total"], 5)

    def test_private_image_validation_and_manual_fallback(self):
        self.seed()
        self.op("season/close-registration")
        a = self.people[1]

        def submit(target, data):
            return a.post(
                "/api/score-disputes",
                data={"target_player_id": target},
                files={"image": ("x.png", data, "image/png")},
            )

        pic = b"\x89PNG\r\n\x1a\nabc"
        for target, data in [
            (1, pic),
            (2, b"<svg>"),
            (2, pic + b"x" * (2 * 1024 * 1024)),
        ]:
            self.assertEqual(submit(target, data).status_code, 400)
        with patch(
            "app.routers.reviews.vision",
            return_value={"nickname": "选手2", "mmr": 3200, "confidence": 0.9},
        ):
            self.assertEqual(submit(2, pic).json()["status"], "auto_rejected")
            self.assertEqual(submit(3, pic).json()["status"], "pending_manual")
        self.assertEqual(submit(4, pic).json()["status"], "pending_manual")
        self.assertEqual(submit(5, pic).status_code, 429)
        self.assertEqual(self.people[2].get("/api/evidence/1").status_code, 404)

    def test_opendota_requires_operator_and_roster_match(self):
        self.elect()
        v = self.start()
        for _ in range(16):
            v = self.choose(v)
        b = self.c.get("/api/bracket").json()
        other = b["matches"][0]["team_b"]
        rows = [
            {
                "account_id": int(
                    self.people[x["player_id"]]
                    .get("/api/me")
                    .json()["steam_friend_code"]
                ),
                "player_slot": 128 * side + j,
            }
            for side, team in enumerate((1, other))
            for j, x in enumerate(b["teams"][team - 1]["members"])
        ]
        path = "/api/ops/matches/1/preview?dota_match_id=12345"
        self.assertEqual(self.c.get(path).status_code, 401)
        with (
            patch.dict(os.environ, {"CUP_PREVIEW": "", "DOTA_LEAGUE_ID": "88"}),
            patch("app.services.league.httpx.get") as fetch,
        ):
            fetch.return_value.json.return_value = {
                "match_id": 12345,
                "leagueid": 88,
                "players": rows,
                "start_time": self.now // 1000,
                "radiant_win": True,
            }
            self.assertEqual(self.success(self.ops.get(path))["winner_team"], 1)
            self.assertNotIn("985600", str(fetch.call_args))
            rows[0]["account_id"] = None
            self.assertEqual(self.ops.get(path).status_code, 409)
        self.assertEqual(
            self.c.get("/api/bracket").json()["matches"][0]["status"], "pending"
        )

    def test_fish_private_input_and_provider(self):
        self.seed()
        with (
            patch.dict(
                os.environ,
                {
                    "FISH_PROVIDER": "responses",
                    "FISH_API_KEY": "dummy",
                    "FISH_BASE_URL": "https://example.invalid/api",
                    "FISH_MODEL": "test-model",
                    "FISH_RESPONSES_BASE_URL": "",
                    "FISH_RESPONSES_MODEL": "",
                },
            ),
            patch("app.services.fish.httpx.post") as send,
        ):
            send.return_value.json.return_value = {
                "status": "completed",
                "output": [
                    {
                        "type": "message",
                        "role": "assistant",
                        "content": [{"type": "output_text", "text": "测试回复"}],
                    }
                ],
            }
            self.c.post("/api/fish/chat", json={"message": "怎么投票"})
            self.assertFalse(send.called)
            reply = self.people[1].post("/api/fish/chat", json={"message": "怎么投票"})
            self.assertEqual(self.success(reply)["reply"], "测试回复")
            self.assertTrue(send.call_args.args[0].endswith("/responses"))
            self.assertNotIn("985600", str(send.call_args))
            self.assertNotIn("选手1", str(send.call_args))

    def test_end_retention_and_expired_session(self):
        self.seed()
        self.op("season/close-registration")
        self.op("season/end", reason="结束")
        self.now += 30 * clock.DAY
        self.assertEqual(self.c.get("/api/home").json()["player_count"], 0)
        self.assertEqual(self.people[1].get("/api/me").status_code, 401)
        with db.engine().connect() as conn:
            p = (
                conn.execute(select(t.players).where(t.players.c.id == 1))
                .mappings()
                .one()
            )
            self.assertEqual(p["nickname"], "已删除-1")
            for key in ("password_hash", "steam_friend_code", "signup_ip_hash"):
                self.assertIsNone(p[key])
            self.assertEqual(p["rivals"], [])

    def test_optional_invite_and_operator_throttling(self):
        with patch.object(config, "INVITE_CODE", "only-for-this-test"):
            self.assertEqual(
                self.c.post("/api/signup", json=profile(1)).status_code, 403
            )
            self.success(
                self.c.post("/api/invite", json={"invite": "only-for-this-test"})
            )
            self.success(self.c.post("/api/signup", json=profile(1)))
        for _ in range(5):
            self.assertEqual(
                self.c.post("/api/ops/login", json={"password": "wrong"}).status_code,
                401,
            )
        self.assertEqual(
            self.c.post("/api/ops/login", json={"password": "wrong"}).status_code, 429
        )
        self.success(
            self.c.post("/api/ops/login", json={"password": "test-only-password"})
        )
        self.success(self.c.post("/api/ops/logout-all"))
        self.assertEqual(self.ops.get("/api/ops/state").status_code, 401)
        self.assertEqual(self.c.get("/api/me").status_code, 200)

    def test_reserve_priority_frozen_queue_and_close(self):
        self.elect()
        self.op("periods/open")
        r = self.all_act("depart", (1, 2, 5, 6))
        self.assertEqual([x["player_id"] for x in r["captains"]], [1, 2, 5, 6])
        r = self.act(3, "depart")
        self.assertEqual([x["player_id"] for x in r["captains"]], [1, 2, 3, 5])
        self.act(4, "depart")
        for i in [5, *range(7, 23), 6]:
            self.act(i, "board")
        r = self.act(4, "undepart")
        self.assertEqual(r["queue"][0]["player_id"], 7)
        self.assertEqual(r["counts"]["depart"], 4)
        self.assertEqual(self.people[6].post("/api/period/close").status_code, 403)
        r = self.act(3, "undepart")
        self.assertEqual(len(r["queue"]), 16)
        r = self.act(3, "depart")
        self.assertEqual(r["queue"][-1]["player_id"], 6)
        closed = self.all_act("close", (1, 2, 3, 5))
        self.assertEqual(len({x["player_id"] for x in closed["roster"]}), 20)
        self.assertEqual(self.act(4, "depart")["roster"], closed["roster"])
        r = self.all_act("reopen", (1, 2, 3))
        self.assertNotIn(5, [x["player_id"] for x in r["queue"]])
        self.assertEqual([x["player_id"] for x in r["captains"]], [1, 2, 3, 4])

    def test_consecutive_auto_picks_after_timeout(self):
        self.elect()
        with db.engine().begin() as conn:
            conn.execute(
                t.players.update().where(t.players.c.id == 17).values(mmr=4900)
            )
        v = self.start()
        while v["pick_no"] <= 12:
            if v["current_captain_id"] == 1:
                self.now = v["turn_void_at_ms"] + 1
                v = self.c.get("/api/draft").json()
            v = self.choose(v)
        self.assertEqual(v["order"][12:], [1] * 4)
        self.now = v["turn_void_at_ms"]
        self.assertEqual(self.c.get("/api/draft").json()["pick_no"], 13)
        self.now += 1
        v = self.c.get("/api/draft").json()
        self.assertEqual(v["status"], "done")
        self.assertEqual(
            [x["player_id"] for x in v["teams"][0]["picks"]], [20, 17, 19, 18]
        )
        self.assertTrue(all(len(team["picks"]) == 4 for team in v["teams"]))
        self.assertEqual(self.c.get("/api/draft").json()["version"], v["version"])

    def test_multiple_missing_members(self):
        self.elect()
        v = self.start()
        for _ in range(16):
            v = self.choose(v)
        for pid in [5, 12]:
            self.op(
                "periods/1/roster-change", team_id=1, out_player_id=pid, kind="less_one"
            )
        self.op("matches/1/result", winner_team=1, played_at=self.now)
        played = {e["player_id"] for e in self.c.get("/api/reports/1").json()["events"]}
        self.assertTrue({5, 12}.isdisjoint(played))

    def test_security_headers_and_write_origin(self):
        health = self.c.get("/api/health")
        self.assertEqual(health.headers["x-frame-options"], "DENY")
        self.assertEqual(health.headers["x-content-type-options"], "nosniff")
        self.assertIn("script-src 'self'", health.headers["content-security-policy"])
        self.assertIn("frame-ancestors 'none'", health.headers["content-security-policy"])
        invalid = [
            {"Origin": "https://evil.invalid"},
            {"Origin": "null"},
            {"Origin": "http://testserver.evil.invalid"},
            {"Sec-Fetch-Site": "cross-site"},
            {"Sec-Fetch-Site": "same-site"},
        ]
        for headers in invalid:
            with self.subTest(headers=headers):
                response = self.c.post(
                    "/api/invite", json={"invite": ""}, headers=headers
                )
                self.assertEqual(response.status_code, 403)
                self.assertEqual(response.headers["x-frame-options"], "DENY")
        same = self.c.post(
            "/api/invite",
            json={"invite": ""},
            headers={"Sec-Fetch-Site": "same-origin"},
        )
        self.success(same)
