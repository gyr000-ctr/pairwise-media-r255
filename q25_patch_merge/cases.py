# -*- coding: utf-8 -*-
"""种子语料：基础记录表与修补流。"""
import random


def base_records(nrec, seed, lo=2, hi=5):
    rnd = random.Random(seed)
    recs = []
    for rid in range(nrec):
        k = rnd.randrange(lo, hi + 1)
        recs.append((rid, tuple((fid, rnd.randrange(1 << 20)) for fid in range(1, k + 1))))
    return recs


def clean_patches(base, n, seed):
    rnd = random.Random(seed)
    cells = [(rid, fid) for rid, fields in base for fid, _ in fields]
    out = []
    for _ in range(n):
        rid, fid = rnd.choice(cells)
        out.append((rnd.randrange(1 << 30), rid, fid, rnd.randrange(1 << 20)))
    return out


def dirty_patches(base, seed):
    rnd = random.Random(seed)
    cells = [(rid, fid) for rid, fields in base for fid, _ in fields]
    out = []
    for k in range(70):
        rid, fid = rnd.choice(cells)
        seq = 1000 + k
        value = rnd.randrange(1 << 20)
        out.append((seq, rid, fid, value))
        if k % 6 == 0:
            out.append((seq, rid, fid, value))
        elif k % 6 == 2:
            out.append((seq, rid, fid, (value + 1) & 0xFFFFF))
        elif k % 6 == 4:
            out.append((seq - 5000, rid, fid, 7))
    out.append((10, 9999, 1, 5))
    out.append((10, base[0][0], 99, 5))
    out.append((-1, base[0][0], base[0][1][0][0], 5))
    out.append((5, base[0][0], base[0][1][0][0], 1 << 40))
    out.append((5, base[0][0]))
    out.append([5, base[0][0], base[0][1][0][0], 5])
    out.append((5, base[0][0], base[0][1][0][0], "7"))
    return out


def correctness_cases():
    small = base_records(6, 1)
    mid = base_records(12, 2)
    empty = base_records(3, 3)
    return [
        ("small", small, clean_patches(small, 40, 11)),
        ("mid", mid, clean_patches(mid, 120, 12)),
        ("empty_patches", empty, []),
        ("dirty", mid, dirty_patches(mid, 13)),
        ("no_base", [], clean_patches(small, 9, 14)),
    ]


def big_base():
    return base_records(20, 21)


def big_patches():
    return clean_patches(big_base(), 150000, 77)


def timing_base():
    return base_records(20, 22)


def timing_patches():
    return clean_patches(timing_base(), 9000, 78)


def baseline_merge(base, patches):
    """现网朴素实现：每来一条补丁就整表重建一次，并且只看最后到达的那条。"""
    rows = [(rid, list(fields)) for rid, fields in base]
    for seq, rid, fid, value in patches:
        fresh = []
        for r, fields in rows:
            out = []
            for f, v in fields:
                if r == rid and f == fid:
                    v = value
                out.append((f, v))
            fresh.append((r, out))
        rows = fresh
    return [(rid, tuple(fields)) for rid, fields in rows]
