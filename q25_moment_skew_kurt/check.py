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
BAD = []


def need(ok, msg):
    if not ok:
        BAD.append(msg)
        print("不合格:", msg)



from core import Moments

for name, samples in cases.correctness_cases():
    exp = GOLD[name]
    box = Moments()
    rej = 0
    for i in range(0, len(samples), 97):
        rej += box.update(samples[i:i + 97])
    need(rej == exp["rej"], "%s 拒绝计数 %d != %d" % (name, rej, exp["rej"]))
    if exp["kind"] == "err":
        threw = False
        try:
            box.result()
        except ValueError:
            threw = True
        need(threw, "%s 样本不足时应抛错" % name)
        continue
    got = box.result()
    for idx in range(5):
        e = exp["value"][idx]
        g = got[idx]
        ok = abs(g - e) <= 1e-12 * (1.0 + abs(e))
        need(ok, "%s 第 %d 项偏差过大: %r vs %r" % (name, idx, g, e))

clean = cases.offset_samples(2000, 21)
mixed = []
for k, v in enumerate(clean):
    mixed.append(v)
    if k % 60 == 13:
        mixed.append(float("nan"))
    elif k % 60 == 41:
        mixed.append(None)
a = Moments()
ra = a.update(clean)
b = Moments()
rb = b.update(mixed)
need(rb > 0, "非法采样未被拒绝")
need(a.result() == b.result(), "非法采样改动了已累积结果")

small = cases.small_mem_samples()
big = cases.mem_samples()
it_small = iter(small)
it_big = iter(big)
tracemalloc.start()
base = tracemalloc.get_traced_memory()[0]
Moments().update(it_small)
cur, peak_small = tracemalloc.get_traced_memory()
tracemalloc.stop()
box = Moments()
tracemalloc.start()
base2 = tracemalloc.get_traced_memory()[0]
box.update(it_big)
box.result()
cur2, peak_big = tracemalloc.get_traced_memory()
tracemalloc.stop()
need(peak_small - base <= 2048, "小样本峰值 %d 字节超限" % (peak_small - base))
need(peak_big - base2 <= 2048, "大样本峰值 %d 字节超限" % (peak_big - base2))
print("峰值额外内存 %d / %d 字节" % (peak_small - base, peak_big - base2))

t0 = time.perf_counter()
mom = Moments()
mom.update(iter(cases.bench_samples()))
mom.result()
elapsed = time.perf_counter() - t0
need(elapsed <= 3.0, "20 万采样耗时 %.2f 秒" % elapsed)
print("20 万采样耗时 %.3f 秒" % elapsed)

if BAD:
    print("%d 项不合格" % len(BAD))
    sys.exit(1)
print("全部通过")
