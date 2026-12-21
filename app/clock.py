import time

DAY = 86_400_000


def now_ms():
    return time.time_ns() // 1_000_000
