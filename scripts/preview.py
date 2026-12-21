"""An isolated local rehearsal, never a connection to production."""

import argparse
import os
import sys
import tempfile
from pathlib import Path

import uvicorn

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=8717)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as directory:
        os.environ.update(
            DB_PATH=str(Path(directory) / "preview.db"),
            DATABASE_URL="",
            VERCEL="",
            INVITE_CODE="",
            OPS_PASSWORD="preview-ops-only",
            CUP_PREVIEW="1",
            FISH_API_KEY="",
            VISION_API_KEY="",
        )
        from app import clock, db, schema
        from app.routers.pages import password_hash

        db.init_db()
        with db.engine().begin() as conn:
            for i in range(1, 29):
                conn.execute(
                    schema.players.insert().values(
                        nickname=f"企鹅{i:02d}",
                        password_hash=password_hash("preview"),
                        mmr=2500 + 125 * i,
                        positions=[(i - 1) % 5 + 1],
                        steam_friend_code=str(76000000 + i),
                        willing_captain=int(i <= 6),
                        intro="来打一场！",
                        allies=["企鹅02"] if i == 1 else ["企鹅01"] if i == 2 else [],
                        rivals=[f"企鹅{29 - i:02d}"] if i in (3, 4, 25, 26) else [],
                        created_at=clock.now_ms(),
                    )
                )
        print("测试选手 企鹅01 至 企鹅28 · 密码 preview · 运营口令 preview-ops-only")
        try:
            uvicorn.run("app.main:app", host="127.0.0.1", port=args.port)
        finally:
            db.engine().dispose()


if __name__ == "__main__":
    main()
