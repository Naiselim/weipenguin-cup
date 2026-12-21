"""Server-side OpenAI-compatible model client for the tournament assistant."""

import logging
import os
from datetime import UTC, date, datetime

import httpx
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from app import config, db

logger = logging.getLogger(__name__)
FALLBACK_REPLY = "我只知道公开赛规和赛季进度。你可以问我报名、投票、选人、赛程和积分，也可以在群里找 BinBin。"
RULES = [
    (
        ("投票", "候选", "举荐", "自荐"),
        "勾选愿意当话事人才参选。每人可选 0–4 位，包括自己，可改票。前四当选，第五、第六候补。同票看恩怨对数、羁绊对数，再抽签。",
    ),
    (
        ("上车", "发车", "关车", "开门", "清车", "候补"),
        "4 位话事人到齐发车，前 16 人上车，其余按顺序排队。关门和开始选人各需 4 票，重新开门需 3 票，清车需 2 票。发车后话事人取消来由候补顶班。",
    ),
    (
        ("选人", "试选", "蛇形", "预算", "超时", "组队"),
        "话事人按天梯分从低到高蛇形选 4 轮，每手 60 秒，另有 1.5 秒网络宽限。超时和后面最近的另一位换顺位，末手超时自动归队。位置只作参考。",
    ),
    (
        ("宿敌", "战友", "积分", "称号", "羁绊"),
        "互填才成立，混填算宿敌。羁绊同队每局胜负各 ±5，宿敌对阵胜负各 ±7。到阵每期 +1，破阵每胜 +3，夺冠 +5。两榜分开算。",
    ),
    (
        ("时间", "赛程", "几点", "开赛", "哪天", "赛制", "规则"),
        "S1 共 4 期，每期 4 队各 5 人，单败 BO1。白天登记，当晚选人和两场半决赛，决赛可另约。具体时间看群公告。",
    ),
    (
        ("公示", "异议", "举报", "分数", "SP"),
        "报名截止后公示 24 小时。SP 为天梯分除以 100 四舍五入。异议请上传截图，改分由运营确认，举报由运营人工核实。",
    ),
    (
        ("报名", "名额", "几位", "满了", "几人", "多少人", "剩余"),
        "报名不限人数，满 20 人且至少 4 位愿意当话事人才能截止。用本人已出分大号和 Steam 好友代码报名，切勿提供 Steam 密码或验证码。",
    ),
]


def tournament_answer(message, stage, count):
    answer = next(
        (answer for keys, answer in RULES if any(k in message for k in keys)),
        FALLBACK_REPLY,
    )
    return f"{stage}，已报名 {count} 人。{answer}"


def _system_prompt(stage, count):
    return (
        f"你是微企鹅杯大肥鱼，简短回答公开赛事规则。当前{stage}，已报名 {count} 人。只引用以下事实，不猜测赛果，不提供私人资料、密码、好友代码或单向关系。"
        + "".join(rule for _, rule in RULES)
    )


def _reserve_call(player_id: int, day: date) -> bool:
    limit = int(os.getenv("FISH_DAILY_LIMIT", "10"))
    if limit <= 0:
        return False
    with db.engine().begin() as conn:
        used = conn.scalar(
            text("""
            INSERT INTO s1_fish_usage (player_id, usage_day, calls) VALUES (:id, :day, 1)
            ON CONFLICT (player_id, usage_day) DO UPDATE SET calls = s1_fish_usage.calls + 1
            WHERE s1_fish_usage.calls < :limit RETURNING calls
        """),
            {"id": player_id, "day": day.isoformat(), "limit": limit},
        )
    return used is not None


def _log(model, ok, usage):
    from app import clock, schema

    try:
        with db.engine().begin() as conn:
            conn.execute(
                schema.logs.insert().values(
                    model=model,
                    ok=int(ok),
                    at=clock.now_ms(),
                    tokens_in=usage.get("input_tokens", usage.get("prompt_tokens")),
                    tokens_out=usage.get(
                        "output_tokens", usage.get("completion_tokens")
                    ),
                )
            )
    except (
        httpx.InvalidURL,
        SQLAlchemyError,
        httpx.HTTPError,
        ValueError,
        KeyError,
        TypeError,
        IndexError,
        AttributeError,
    ):
        logger.warning("大肥鱼用量记录失败", exc_info=True)


def _responses_text(data: dict) -> str:
    # Responses can include reasoning and tool calls before the final assistant message.
    if data.get("error") or data.get("status") != "completed":
        raise ValueError("model response did not complete")
    return "".join(
        part["text"]
        for item in data.get("output", [])
        if item.get("type") == "message" and item.get("role") == "assistant"
        for part in item.get("content", [])
        if part.get("type") == "output_text" and isinstance(part.get("text"), str)
    )


def _call_model(agent: dict, messages: list[dict]) -> tuple[str, dict]:
    base_url = agent["base_url"].rstrip("/")
    payload = {
        "model": agent["model"],
        "temperature": agent["temperature"],
        "stream": False,
    }
    if agent["provider"] == "responses":
        endpoint = base_url + "/responses"
        payload.update(
            input=messages, max_output_tokens=agent["max_tokens"], store=False
        )
    else:
        endpoint = base_url + "/chat/completions"
        payload.update(messages=messages, max_tokens=agent["max_tokens"])

    response = httpx.post(
        endpoint,
        headers={"Authorization": "Bearer " + agent["api_key"]},
        json=payload,
        timeout=20.0,
    )
    response.raise_for_status()
    data = response.json()
    if agent["provider"] == "responses":
        content = _responses_text(data)
    else:
        content = data["choices"][0]["message"]["content"]
        if isinstance(content, list):
            content = "".join(
                p if isinstance(p, str) else p.get("text", "") for p in content
            )
    if not isinstance(content, str) or not content.strip():
        raise ValueError("empty model response")
    return content.strip(), data.get("usage") or {}


def chat(message, player_id, stage, count):
    agent = config.agent_config()
    if (
        not player_id
        or not agent["api_key"]
        or not agent["base_url"]
        or not agent["model"]
        or agent["provider"] not in ("chat", "responses")
    ):
        return tournament_answer(message, stage, count)
    try:
        if not _reserve_call(player_id, datetime.now(UTC).date()):
            return "今天的提问次数用完了，赛事进度请看首页。"
        messages = [
            {"role": "system", "content": _system_prompt(stage, count)},
            {"role": "user", "content": message},
        ]
        reply, usage = _call_model(agent, messages)
        _log(agent["provider"], True, usage)
        return reply
    except (
        httpx.InvalidURL,
        SQLAlchemyError,
        httpx.HTTPError,
        ValueError,
        KeyError,
        TypeError,
        IndexError,
        AttributeError,
    ):
        logger.warning("模型不可用，使用本地赛规")
        _log(agent["provider"], False, {})
        return tournament_answer(message, stage, count)
