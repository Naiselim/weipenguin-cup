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
        ("超时", "让位", "自动归", "剩余手"),
        "每手 60 秒加 1.5 秒网络宽限，超时不扣分。与后面最近的另一位话事人交换顺位，轮到时重新计时。若剩余手全属同一人，超时后按 SP 从高到低、同分按昵称连续自动归队，不再逐手计时。",
    ),
    (
        ("放鸽子", "退出", "拒绝递补", "临阵脱逃", "少打", "缺人"),
        "开选前取消来不扣分。开选后在任话事人放鸽子记话事人积分 −7，弃权、退出或拒绝递补记宝可梦积分 −7。缺几人就先补几人，补不满再协商少打，谈不拢则弃权。运营逐人登记。",
    ),
    (
        ("总榜", "排名", "积分", "领头鹅", "分榜", "两榜", "track"),
        "总榜 = 话事人积分 + 宝可梦积分，可按期或身份查看。候补平时拿宝可梦分，顶班或递补时拿话事人分，原积分保留。不在任的正式话事人当期 0 分。总榜累计第一是领头鹅，同分并列。",
    ),
    (
        ("车位", "冻结", "排队", "挤", "上车", "下车"),
        "前 16 人上车，其余排队。候补顶班时冻结原车位，后面的人临时前移。关门前被挤出就恢复原位，补位者退回原排位，没上车的不能插队。顶班到关门，冻结车位作废。",
    ),
    (
        ("关门", "关车", "开门", "清车", "开始选人"),
        "满 4 席且有 16 位宝可梦才能 4 票关门。关门后换席要先由原在任话事人 3 票重新开门，重排后再 4 票关门。4 票开始选人，开选前可 2 票清车。",
    ),
    (
        ("发车", "候补", "顶班", "取消来", "出勤"),
        "正式和候补都能点发车或取消来。到场正式优先，再按第 5、第 6 名补位，满 4 席发车。正式后来会挤掉顺位最低的顶班候补。候补顶班时车位冻结，关门前被挤出就恢复原位。关门后换人须先 3 票重新开门。",
    ),
    (
        ("投票", "候选", "举荐", "自荐"),
        "勾选愿意当话事人才参选。每人可选 0–4 位，包括自己，可改票。前四当选，第五、第六候补。同票看恩怨对数、羁绊对数，再抽签。",
    ),
    (
        ("选人", "试选", "蛇形", "预算", "组队"),
        "当期在任话事人按天梯分从低到高蛇形选 4 轮，每手 60 秒加 1.5 秒宽限。超时与后面最近的另一位换顺位，剩余全是自己的手时连续自动归队。位置只作参考。",
    ),
    (
        ("分有什么用", "旗鼓相当", "称号", "分差"),
        "到阵每期 +1，每胜破阵 +3，夺冠 +5。按选人完成时的队伍总 SP，低至少 10 分却赢，胜队宝可梦每人 +7；双方相差不超过 5 分，胜队宝可梦每人 +1。",
    ),
    (
        ("宿敌", "战友", "羁绊", "混填"),
        "互填才成立，混填算宿敌。羁绊同队每局胜负各 ±5，宿敌对阵胜负各 ±7。混填双方都出场后，填宿敌方 +5、填战友方 −5，仅结算一次，不计当期 MVP。",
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
        (
            answer
            for keys, answer in RULES
            if any(k.casefold() in message.casefold() for k in keys)
        ),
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
