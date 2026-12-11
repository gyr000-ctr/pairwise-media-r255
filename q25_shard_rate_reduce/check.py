# -*- coding: utf-8 -*-
import base64
import marshal
import os
import struct
import sys
import time
import tracemalloc

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import cases


def _gold():
    with open(os.path.join(HERE, "gold", "gold.b64"), "rb") as f:
        return marshal.loads(base64.b64decode(f.read()))


GOLD = _gold()


def best(fn):
    b = 9e9
    for _ in range(3):
        t0 = time.perf_counter()
        fn()
        dt = time.perf_counter() - t0
        if dt < b:
            b = dt
    return b

BAD = []


def need(ok, msg):
    if not ok:
        BAD.append(msg)
        print("不合格:", msg)



from core import reduce_shards

for name, events in cases.correctness_cases():
    rows, rej = reduce_shards(events)
    exp = GOLD[name]
    need(rej == exp[1], "%s 拒绝计数 %d != %d" % (name, rej, exp[1]))
    got = [(k, n, d, struct.pack("<d", v)) for (k, n, d, v) in rows]
    need(got == exp[0], "%s 归约结果不一致" % name)

events = cases.big_events()
tracemalloc.start()
base = tracemalloc.get_traced_memory()[0]
rows, rej = reduce_shards(iter(events))
cur, peak = tracemalloc.get_traced_memory()
tracemalloc.stop()
extra = peak - base
need(extra <= 16384, "峰值额外内存 %d 字节超限" % extra)
need(len(rows) == 8 and rej == 0, "大输入归约结果不完整")
print("峰值额外内存 %d 字节" % extra)

ev = cases.timing_events()
tb = best(lambda: cases.baseline_reduce(ev))
tr = best(lambda: reduce_shards(ev))
ratio = tb / max(tr, 1e-9)
need(ratio >= 3.0, "吞吐仅 %.1f 倍" % ratio)
print("相对既有朴素实现 %.1f 倍" % ratio)

if BAD:
    print("%d 项不合格" % len(BAD))
    sys.exit(1)
print("全部通过")
