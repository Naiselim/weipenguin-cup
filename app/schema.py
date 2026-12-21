"""S1 tables are isolated from legacy registrations and their unverified cookies."""

from sqlalchemy import (
    JSON,
    BigInteger,
    Column,
    ForeignKey,
    Index,
    Integer,
    LargeBinary,
    MetaData,
    String,
    Table,
    Text,
    UniqueConstraint,
)

schema = MetaData()


def table(name, *columns):
    return Table("s1_" + name, schema, *columns, sqlite_autoincrement=name == "players")


def key():
    return Column("id", Integer, primary_key=True)


season = table("season", key(), Column("state", JSON, nullable=False))
players = table(
    "players",
    key(),
    Column("nickname", String(64), nullable=False, unique=True),
    Column("password_hash", Text),
    Column("steam_friend_code", String(20)),
    Column("mmr", Integer, nullable=False),
    Column("positions", JSON),
    Column("intro", Text),
    Column("allies", JSON),
    Column("rivals", JSON),
    Column("willing_captain", Integer),
    Column("signup_ip_hash", Text),
    Column("created_at", BigInteger),
    Column("anonymized_at", BigInteger),
)

sessions = table(
    "sessions",
    Column("digest", String(64), primary_key=True),
    Column("player_id", ForeignKey(players.c.id, ondelete="CASCADE")),
    Column("expires", BigInteger, nullable=False),
)
limits = table("rate_limit", key(), Column("bucket", Text), Column("at", BigInteger))
Index("s1_rate_window", limits.c.bucket, limits.c.at)
audit = table(
    "audit",
    key(),
    Column("at", BigInteger),
    Column("actor", Text),
    Column("action", Text),
    Column("detail", JSON),
)
votes = table(
    "votes",
    Column("player_id", ForeignKey(players.c.id), primary_key=True),
    Column("choices", JSON, nullable=False),
)
titles = table(
    "title_defs",
    Column("code", Text, primary_key=True),
    Column("name", Text),
    Column("points", Integer),
)
ledger = table(
    "points_ledger",
    key(),
    Column("event_key", Text, unique=True, nullable=False),
    Column("period", Integer),
    Column("player_id", ForeignKey(players.c.id), nullable=False),
    Column("board", Text),
    Column("code", ForeignKey(titles.c.code)),
    Column("delta", Integer),
    Column("match_id", Integer),
    Column("peer", Integer),
    Column("pick_no", Integer),
)
cases = table(
    "cases",
    key(),
    Column("category", Text),
    Column("round", Integer),
    Column("day", Integer),
    Column("created_at", BigInteger),
    Column("kind", Text),
    Column("author", Integer),
    Column("target", Integer),
    Column("status", Text),
    Column("note", Text),
    Column("extracted", JSON),
    Column("reply", Text),
    Column("reason", Text),
    UniqueConstraint("category", "round", "day", "target"),
)
evidence = table(
    "evidence",
    key(),
    Column("case_id", ForeignKey(cases.c.id, ondelete="CASCADE")),
    Column("owner", Integer),
    Column("mime", Text),
    Column("data", LargeBinary),
    Column("expires", BigInteger),
    Column("side", Text),
)
usage = table(
    "fish_usage",
    Column("player_id", ForeignKey(players.c.id, ondelete="CASCADE"), primary_key=True),
    Column("usage_day", Text, primary_key=True),
    Column("calls", Integer),
)
logs = table(
    "agent_logs",
    key(),
    Column("model", Text),
    Column("ok", Integer),
    Column("tokens_in", Integer),
    Column("tokens_out", Integer),
    Column("at", BigInteger),
)
