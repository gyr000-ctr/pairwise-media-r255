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



from core import merge_patches

for name, base, patches in cases.correctness_cases():
    exp = GOLD[name]
    rows, rej = merge_patches(base, patches)
    need(rej == exp[1], "%s 拒绝计数 %d != %d" % (name, rej, exp[1]))
    need(rows == exp[0], "%s 合并结果不一致" % name)
    rows2, rej2 = merge_patches(base, list(reversed(patches)))
    need((rows2, rej2) == (rows, rej), "%s 结果与补丁到达顺序有关" % name)
    rows3, rej3 = merge_patches(base, patches + patches)
    need(rows3 == rows, "%s 结果与重复次数有关" % name)

base = cases.big_base()
patches = cases.big_patches()
tracemalloc.start()
base_mark = tracemalloc.get_traced_memory()[0]
merge_patches(base, iter(patches))
cur, peak = tracemalloc.get_traced_memory()
tracemalloc.stop()
extra = peak - base_mark
need(extra <= 49152, "峰值额外内存 %d 字节超限" % extra)
print("峰值额外内存 %d 字节" % extra)

tb_base = cases.timing_base()
tb_patches = cases.timing_patches()
tb = best(lambda: cases.baseline_merge(tb_base, tb_patches))
tr = best(lambda: merge_patches(tb_base, tb_patches))
ratio = tb / max(tr, 1e-9)
need(ratio >= 8.0, "吞吐仅 %.1f 倍" % ratio)
print("相对既有朴素实现 %.1f 倍" % ratio)

if BAD:
    print("%d 项不合格" % len(BAD))
    sys.exit(1)
print("全部通过")
