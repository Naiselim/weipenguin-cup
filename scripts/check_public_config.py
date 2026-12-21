"""Scan Git objects without echoing their contents. Requires only Python and Git."""

import argparse
import os
import re
import subprocess
import sys
from pathlib import Path

# Identifiers specific to a deployment belong in local Git metadata or a CI secret.
ROOT = Path(__file__).resolve().parents[1]
MODEL_FILES = {"app/config.py", "app/services/fish.py", "app/routers/reviews.py"}
URL = re.compile(r"https?://(?:[^/\s@]+@)?([a-z0-9.-]+)", re.IGNORECASE)
MODEL_CONTEXT = re.compile(
    r"FISH_|VISION_|模型|大肥鱼|base_url|/responses|chat/completions", re.IGNORECASE
)
MODEL_VALUE = re.compile(
    r"""(?ix)(?:\b(?:FISH_(?:RESPONSES_)?|VISION_)(?:BASE_URL|API_KEY|MODEL|PROVIDER)
    | \b(?:base_url|api_key|model|provider)) ["']?\s*[:=]\s*["']?([\w./:-]+)"""
)
VERSIONED = re.compile(r"(?i)\b[a-z][a-z0-9_-]+-v\d+(?:[.-]\w+)*-\d{6,8}\b")
CREDENTIAL = re.compile(
    r"(?:sk-[a-zA-Z0-9_-]{20,}|gh[pousr]_[a-zA-Z0-9]{30,}|-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----)"
)
SAFE_VALUES = {
    "chat",
    "responses",
    "dummy",
    "test-model",
    "os.getenv",
    "provider",
    "base_url",
    "model",
    "key",
    "str",
    "dict",
    "agent",
    "None",
    "settings",
}
TEST_HOSTS = (".invalid", ".test")


def git(*args, data=None):
    return subprocess.run(
        ["git", *args], cwd=ROOT, input=data, stdout=subprocess.PIPE, check=True
    ).stdout


def private_terms():
    path = Path(
        os.fsdecode(git("rev-parse", "--git-path", "info/private-terms").strip())
    )
    local = ROOT / path
    terms = os.getenv("PRIVATE_CONFIG_TERMS", "").splitlines()
    if local.is_file():
        terms += local.read_text(encoding="utf-8").splitlines()
    return [t.strip().casefold() for t in terms if t.strip()]


def violation(path, data, terms=()):
    if Path(path).name.startswith(".env") or path.endswith(".env"):
        return "environment file"
    text = data.decode("utf-8", errors="replace")
    folded = path.casefold() + "\n" + text.casefold()
    if any(t in folded for t in terms):
        return "private identifier"
    if (
        CREDENTIAL.search(text)
        or VERSIONED.search(text)
        or re.search(
            r"(?i)\b(?:api\.)?(?:router|gateway|proxy)\.[a-z0-9.-]+\.[a-z]{2,}\b", text
        )
    ):
        return "credential or versioned model identifier"
    if b"\0" in data:
        return None
    sensitive = path in MODEL_FILES or path.startswith(("config/", "tests/"))
    for line in text.splitlines():
        if sensitive or MODEL_CONTEXT.search(line) or path == "commit message":
            for host in URL.findall(line):
                if (
                    not host.casefold().endswith(TEST_HOSTS)
                    and host not in {"localhost", "127.0.0.1"}
                    and not (path == "commit message" and host == "github.com")
                ):
                    return "model endpoint"
        for value in MODEL_VALUE.findall(line):
            if value not in SAFE_VALUES and not re.fullmatch(
                r"https?://[\w.-]+\.(?:invalid|test)(?:/[\w./-]*)?", value
            ):
                return "literal model setting"
        if re.search(
            r"""(?i)(?:getenv|environ\.get)\(\s*["'](?:FISH|VISION)_(?:RESPONSES_)?(?:MODEL|BASE_URL|API_KEY)["']\s*,\s*["'][^"']""",
            line,
        ):
            return "model environment fallback"
    return None


def scan(revisions=None):
    # The index is authoritative, even when the working copy contains unstaged fixes.
    trees = [git("write-tree").strip().decode()] if revisions is None else revisions
    objects = {}
    for rev in trees:
        for entry in git("ls-tree", "-rz", rev).split(b"\0"):
            if not entry:
                continue
            meta, path = entry.split(b"\t", 1)
            _, kind, oid = meta.split()
            if kind == b"blob":
                objects.setdefault(oid, set()).add(os.fsdecode(path))
        if revisions is not None:
            objects[rev.encode()] = {"commit message"}
    terms = private_terms()
    failed = False
    payload = git("cat-file", "--batch", data=b"".join(oid + b"\n" for oid in objects))
    offset = 0
    for oid, paths in objects.items():
        header = payload.index(b"\n", offset)
        actual, kind, length = payload[offset:header].split()
        if actual != oid:
            raise ValueError("unexpected Git object")
        data = payload[header + 1 : header + 1 + int(length)]
        offset = header + 2 + int(length)
        if kind == b"commit":
            data = data.partition(b"\n\n")[2]
        for path in paths:
            problem = violation(path, data, terms)
            if problem:
                print(f"Blocked {oid[:10].decode()} ({problem})", file=sys.stderr)
                failed = True
    print(f"Checked {len(objects)} Git objects.")
    return int(failed)


def commits(start, end):
    if not re.fullmatch(r"[0-9a-f]{40,64}", end):
        raise ValueError("invalid commit")
    if not start or not start.strip("0"):
        # Missing base: always inspect the submitted snapshot.
        return [end]
    if not re.fullmatch(r"[0-9a-f]{40,64}", start):
        raise ValueError("invalid base")
    return git("rev-list", end, "^" + start).decode().splitlines() or [end]


def main():
    parser = argparse.ArgumentParser()
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--pre-push")
    group.add_argument("--range", nargs=2, metavar=("BASE", "HEAD"))
    group.add_argument("--message", type=Path)
    args = parser.parse_args()
    if args.message:
        if violation("commit message", args.message.read_bytes(), private_terms()):
            sys.exit("Blocked unsafe commit message")
        return 0
    if args.pre_push:
        revisions = set()
        for row in sys.stdin:
            _, tip, _, base = row.split()
            if not tip.strip("0"):
                continue
            tip = git("rev-parse", tip + "^{commit}").decode().strip()
            if base.strip("0"):
                revisions.update(commits(base, tip))
            else:
                revisions.add(tip)
                revisions.update(
                    git("rev-list", tip, "--not", "--remotes=" + args.pre_push)
                    .decode()
                    .splitlines()
                )
        return scan(sorted(revisions))
    return scan(commits(*args.range) if args.range else None)


if __name__ == "__main__":
    sys.exit(main())
