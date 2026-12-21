import os
import unittest
from unittest.mock import patch

from app import config
from app.routers.reviews import vision
from app.services import fish
from scripts.check_public_config import violation


class PublicConfigTest(unittest.TestCase):
    def test_blocked_literals_in_config_docs_and_messages(self):
        endpoint = "https" + "://example.org/api"
        for path, value in [
            ("config/tournament.yaml", "base_url: " + endpoint),
            ("app/config.py", 'os.getenv("FISH_' + 'MODEL", "example")'),
            ("docs/setup.md", "FISH_BASE_URL=" + endpoint),
            ("notes.md", "example-" + "v2-fast-" + "123456"),
            (".env.local", ""),
            ("tests/example.py", "FISH_API_KEY=" + "example"),
            ("commit message", "Some private-marker"),
        ]:
            with self.subTest(path=path):
                self.assertTrue(violation(path, value.encode(), ["private-marker"]))
        self.assertIsNone(violation("app/routers/pages.py", b"router = APIRouter()"))
        self.assertIsNone(violation("tests/mock.py", b"https://example.invalid/v1"))

    def test_missing_or_invalid_settings_do_not_send_any_request(self):
        base = {
            "FISH_API_KEY": "dummy",
            "FISH_MODEL": "test-model",
            "FISH_BASE_URL": "https://example.invalid",
        }
        bad = [{k: ""} for k in base]
        bad += [
            {"FISH_PROVIDER": str(False)},
            {"FISH_PROVIDER": "responses", "FISH_RESPONSES_MODEL": "test-model"},
        ]
        with (
            patch("httpx.post") as send,
            patch.object(fish, "_reserve_call") as reserve,
        ):
            for overrides in bad:
                with patch.dict(os.environ, {**base, **overrides}, clear=True):
                    self.assertIn("发车", fish.chat("候补怎么发车", 1, "进行中", 24))
            with patch.dict(
                os.environ, {**base, "VISION_API_KEY": "dummy"}, clear=True
            ):
                self.assertIsNone(vision(b"data", "image/png"))
            reserve.assert_not_called()
            send.assert_not_called()

    def test_protocol_selection_and_isolated_vision(self):
        env = {
            "FISH_BASE_URL": "https://example.invalid",
            "FISH_MODEL": "test-model",
            "FISH_API_KEY": "dummy",
            "VISION_BASE_URL": "https://image.invalid",
            "VISION_MODEL": "test-model",
            "VISION_API_KEY": "dummy",
        }
        with patch.dict(os.environ, env, clear=True), patch("httpx.post") as send:
            send.return_value.json.return_value = {
                "choices": [{"message": {"content": "ok"}}]
            }
            self.assertEqual(fish._call_model(config.agent_config(), [])[0], "ok")
            self.assertEqual(
                send.call_args.args[0], env["FISH_BASE_URL"] + "/chat/completions"
            )
            vision(b"image", "image/png")
            self.assertEqual(
                send.call_args.args[0], env["VISION_BASE_URL"] + "/chat/completions"
            )
            os.environ.update(
                FISH_PROVIDER="responses",
                FISH_RESPONSES_MODEL="test-model",
                FISH_RESPONSES_BASE_URL="https://other.invalid",
            )
            self.assertEqual(config.agent_config()["base_url"], "https://other.invalid")

    def test_local_and_model_rules_agree(self):
        prompt = fish._system_prompt("进行中", 24)
        for query, fact in [
            ("候补也能发车吗", "正式和候补都能点发车"),
            ("候补车位会怎样", "恢复原位"),
            ("总榜怎么算", "话事人积分 + 宝可梦积分"),
            ("选人超时", "连续自动归队"),
        ]:
            self.assertIn(fact, fish.tournament_answer(query, "进行中", 24))
            self.assertIn(fact, prompt)
