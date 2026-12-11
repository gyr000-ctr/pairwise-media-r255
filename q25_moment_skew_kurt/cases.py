# -*- coding: utf-8 -*-
"""种子语料：大偏移、小起伏、长尾的采样序列。"""
import random
from math import inf, nan


def offset_samples(n, seed, base=10000, spread=200):
    rnd = random.Random(seed)
    return [base + rnd.randrange(-spread, spread + 1) for _ in range(n)]


def heavy_samples(n, seed, base=10000):
    rnd = random.Random(seed)
    out = []
    for _ in range(n):
        if rnd.random() < 0.02:
            out.append(base + rnd.randrange(-9000, 9001))
        else:
            out.append(base + rnd.randrange(-60, 61))
    return out


def spiky_samples(n, seed):
    rnd = random.Random(seed)
    vals = (9000, 9950, 10000, 10005, 10050, 11000)
    return [rnd.choice(vals) for _ in range(n)]


def tainted_samples(seed):
    base = offset_samples(240, seed)
    out = []
    for k, v in enumerate(base):
        out.append(v)
        if k % 40 == 7:
            out.append(nan)
        elif k % 40 == 19:
            out.append(inf)
        elif k % 40 == 27:
            out.append(-inf)
        elif k % 40 == 31:
            out.append(None)
        elif k % 40 == 35:
            out.append("x")
    return out


def correctness_cases():
    return [
        ("offset", offset_samples(800, 1)),
        ("heavy", heavy_samples(1200, 2)),
        ("spiky", spiky_samples(900, 3)),
        ("constant", [7] * 40),
        ("two", [3, 11]),
        ("single", [5]),
        ("empty", []),
        ("tainted", tainted_samples(4)),
        ("wide", offset_samples(3000, 5, spread=4000)),
    ]


def mem_samples():
    return offset_samples(120000, 9)


def small_mem_samples():
    return offset_samples(12000, 9)


def bench_samples():
    return offset_samples(200000, 10)


def baseline_summary(samples):
    """现网朴素实现：一遍累加四阶幂和再相减。"""
    n = 0
    s1 = 0.0
    s2 = 0.0
    s3 = 0.0
    s4 = 0.0
    for v in samples:
        if v != v:
            continue
        n += 1
        s1 += v
        s2 += v * v
        s3 += v * v * v
        s4 += v * v * v * v
    mean = s1 / n
    var = s2 / n - mean * mean
    m3 = s3 / n - 3.0 * mean * s2 / n + 2.0 * mean * mean * mean
    m4 = s4 / n - 4.0 * mean * s3 / n + 6.0 * mean * mean * s2 / n - 3.0 * mean ** 4
    return (n, mean, var, m3 / var ** 1.5, m4 / (var * var) - 3.0)
