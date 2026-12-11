# -*- coding: utf-8 -*-
"""种子语料：分片上报事件。"""
import random

DENS = (1, 3, 7, 8, 10, 12, 1000, 1024)


def events(n, seed, keys=6):
    rnd = random.Random(seed)
    out = []
    for _ in range(n):
        out.append((
            rnd.randrange(keys),
            rnd.randrange(1, 1000),
            rnd.randrange(0, 1 << 20),
            rnd.choice(DENS),
        ))
    return out


def dirty_events(seed):
    good = events(40, seed)
    out = []
    for k, ev in enumerate(good):
        out.append(ev)
        if k % 7 == 3:
            out.append((ev[0], 0, ev[2], ev[3]))
        elif k % 7 == 5:
            out.append((ev[0], ev[1], ev[2], 0))
        elif k % 7 == 6:
            out.append((ev[0], ev[1], -1, ev[3]))
    out.append(("x", 1, 1, 1))
    out.append((2, 1, 1))
    out.append([3, 1, 1, 1])
    out.append((1 << 40, 1, 1, 1))
    out.append((4, 1 << 25, 1, 1))
    return out


def correctness_cases():
    return [
        ("plain", events(200, 1)),
        ("wide", events(400, 2, keys=12)),
        ("single_key", events(120, 3, keys=1)),
        ("empty", []),
        ("dup_dens", events(300, 4, keys=3)),
        ("dirty", dirty_events(5)),
        ("degenerate", [(0, 1, 0, 1), (0, 2, 0, 7), (1, 5, 3, 3)]),
    ]


def big_events():
    return events(40000, 77, keys=8)


def timing_events():
    return events(20000, 78, keys=6)


def baseline_reduce(events):
    """现网朴素实现：逐事件构造比例再累加，只在干净事件上可用。"""
    from fractions import Fraction
    acc = {}
    for key, w, num, den in events:
        slot = acc.get(key)
        if slot is None:
            slot = acc[key] = [0, Fraction(0)]
        slot[0] += w
        slot[1] += Fraction(w * num, den)
    rows = []
    for key in sorted(acc):
        total, s = acc[key]
        v = s / total
        rows.append((key, v.numerator, v.denominator, float(v)))
    return rows
