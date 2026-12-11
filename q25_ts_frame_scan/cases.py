# -*- coding: utf-8 -*-
"""种子语料：按线格式打包的分块字节流。"""
import random

SYNC = 165
TYPES = (1, 2, 3, 4, 5, 7, 9, 15)


def frame(ts, typ, payload):
    body = bytes((typ,)) + len(payload).to_bytes(2, "little") + ts.to_bytes(4, "little") + payload
    return bytes((SYNC,)) + body + bytes(((sum(body) & 255),))


def clean_stream(nframes, seed, lo=0, hi=64):
    rnd = random.Random(seed)
    parts = []
    for _ in range(nframes):
        ln = rnd.randrange(lo, hi + 1)
        parts.append(frame(rnd.randrange(1 << 32), rnd.choice(TYPES), rnd.randbytes(ln)))
    return b"".join(parts)


def every(data, size):
    return [data[i:i + size] for i in range(0, len(data), size)]


def ragged(data, seed, lo=1, hi=29):
    rnd = random.Random(seed)
    out = []
    i = 0
    while i < len(data):
        step = rnd.randrange(lo, hi + 1)
        out.append(data[i:i + step])
        i += step
    return out


def dirty_stream(seed):
    rnd = random.Random(seed)
    parts = []
    for k in range(14):
        payload = rnd.randbytes(rnd.randrange(0, 41))
        f = frame(rnd.randrange(1 << 32), rnd.choice(TYPES), payload)
        if k % 4 == 1:
            f = f[:2] + bytes(((f[2] + 3) & 255,)) + f[3:]
        elif k % 4 == 2:
            f = f[:-1] + bytes(((f[-1] ^ 90) & 255,))
        elif k % 4 == 3:
            parts.append(bytes((SYNC, 0, 9)))
        parts.append(f)
        if k % 5 == 0:
            parts.append(b"\xa5\x00junk")
    return b"".join(parts)


def correctness_cases():
    small = clean_stream(6, 11, 0, 40)
    mid = clean_stream(30, 12, 0, 300)
    big = clean_stream(9, 13, 64, 512)
    dirty = dirty_stream(7)
    junk = dirty[:37]
    return [
        ("clean_whole", [small]),
        ("clean_bytewise", [small[i:i + 1] for i in range(len(small))]),
        ("clean_ragged", ragged(small, 21)),
        ("mid_every64", every(mid, 64)),
        ("mid_clumped", [mid[:3], mid[3:4], mid[4:5], mid[5:]]),
        ("big_single", [big]),
        ("empty", []),
        ("empty_chunks", [b"", b""]),
        ("dirty_ragged", ragged(dirty, 33, 1, 41)),
        ("dirty_every128", every(dirty, 128)),
        ("tail_truncated", [big[:-7]]),
        ("tail_garbage", [small, b"\x00\x00\x00"]),
        ("junk_mixed", [junk, small, None, "abc", bytearray(small)]),
    ]


def clean_chunks():
    return [clean_stream(6, 11, 0, 40)]


def junk_only_chunks():
    return [b"\x00\x11\x22", None, b"\xa5\x01"]


def mem_stream():
    return clean_stream(1400, 99, 400, 512)


def timing_chunks():
    return every(mem_stream(), 4096)


def baseline_scan(chunks, sink=None):
    """现网朴素实现：逐字节推进，负载也逐字节搬，只在整块干净流上可用。"""
    data = b"".join(chunks)
    n = len(data)
    i = 0
    count = 0
    while i < n:
        if data[i] != 165:
            i += 1
            continue
        if i + 8 > n:
            break
        typ = data[i + 1]
        ln = data[i + 2] + 256 * data[i + 3]
        end = i + 8 + ln
        if end + 1 > n:
            break
        payload = bytearray()
        acc = 0
        for j in range(i + 1, end):
            b = data[j]
            acc += b
            if j >= i + 8:
                payload.append(b)
        if (acc & 255) != data[end]:
            i += 1
            continue
        ts = data[i + 4] + 256 * data[i + 5] + 65536 * data[i + 6] + 16777216 * data[i + 7]
        if sink is not None:
            sink((ts, typ, bytes(payload)))
        count += 1
        i = end + 1
    return count
