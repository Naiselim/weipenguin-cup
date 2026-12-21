from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field

from app import config
from app.services.common import active, check
from app.services.fish import chat
from app.store import Cup, cup_session

router = APIRouter(prefix="/api/fish")


session = Depends(cup_session, scope="function")


class ChatIn(BaseModel):
    message: str = Field(min_length=1, max_length=500)


@router.post("/chat")
def fish_chat(payload: ChatIn, cup: Cup = session):
    message = payload.message.strip()
    check(message, "问题不能为空", 400)
    stage = config.STAGE_LABELS[cup.s["status"]]
    count = len(active(cup.players))
    cup.conn.commit()
    return {"reply": chat(message, cup.me, stage, count)}
