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



from core import scan_stream

for name, chunks in cases.correctness_cases():
    got = []
    rej = scan_stream(chunks, got.append)
    exp = GOLD[name]
    need(rej == exp[1], "%s 拒绝计数 %d != %d" % (name, rej, exp[1]))
    need(got == exp[0], "%s 记录序列不一致" % name)

got = []
scan_stream(cases.junk_only_chunks(), got.append)
got = []
rej = scan_stream(cases.clean_chunks(), got.append)
need(rej == 0 and got == GOLD["clean_whole"][0], "非法输入之后再次扫描结果不正确")

data = cases.mem_stream()


def feed():
    for i in range(0, len(data), 4096):
        yield data[i:i + 4096]


tracemalloc.start()
base = tracemalloc.get_traced_memory()[0]
scan_stream(feed(), lambda rec: None)
cur, peak = tracemalloc.get_traced_memory()
tracemalloc.stop()
extra = peak - base
need(extra <= 24576, "峰值额外内存 %d 字节超限" % extra)
print("峰值额外内存 %d 字节" % extra)

chunks = cases.timing_chunks()
tb = best(lambda: cases.baseline_scan(chunks))
tr = best(lambda: scan_stream(chunks, lambda rec: None))
ratio = tb / max(tr, 1e-9)
need(ratio >= 6.0, "吞吐仅 %.1f 倍" % ratio)
print("相对既有朴素实现 %.1f 倍" % ratio)

if BAD:
    print("%d 项不合格" % len(BAD))
    sys.exit(1)
print("全部通过")
