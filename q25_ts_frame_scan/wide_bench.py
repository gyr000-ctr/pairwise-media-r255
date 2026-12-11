# -*- coding: utf-8 -*-
"""两档工作点（紧凑 / 宽放）的常驻与吞吐对照，仅用标准库。

紧凑档 scan_stream(chunks, sink)：满足 24 KB 峰值常驻，吞吐 >= 朴素 6 倍。
宽放档 scan_stream(chunks, sink, wide=True)：放宽到 48 KB 预算，校验和
改用 zlib.adler32，输出与紧凑档逐位一致，吞吐相对紧凑档再翻倍。

运行：python wide_bench.py
"""
import os
import sys
import time
import tracemalloc

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import cases  # noqa: E402
from core import TIGHT_BUDGET, WIDE_BUDGET, scan_stream  # noqa: E402

data = cases.mem_stream()


def feed():
    for i in range(0, len(data), 4096):
        yield data[i:i + 4096]


def peak_memory(wide):
    tracemalloc.start()
    base = tracemalloc.get_traced_memory()[0]
    scan_stream(feed(), lambda rec: None, wide=wide)
    _, peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    return peak - base


def best(fn, repeat=10):
    best_dt = 9e9
    for _ in range(repeat):
        t0 = time.perf_counter()
        fn()
        best_dt = min(best_dt, time.perf_counter() - t0)
    return best_dt


chunks = cases.timing_chunks()
naive_dt = best(lambda: cases.baseline_scan(chunks))
tight_dt = best(lambda: scan_stream(chunks, lambda rec: None, wide=False))
wide_dt = best(lambda: scan_stream(chunks, lambda rec: None, wide=True))
tight_mem = peak_memory(False)
wide_mem = peak_memory(True)

# 两档输出必须逐位一致
tight_rec, wide_rec = [], []
assert scan_stream(chunks, tight_rec.append, wide=False) == scan_stream(
    chunks, wide_rec.append, wide=True
)
assert tight_rec == wide_rec

print("紧凑档: 峰值额外 %6d B (预算 %d)  对朴素 %5.1fx"
      % (tight_mem, TIGHT_BUDGET, naive_dt / tight_dt))
print("宽放档: 峰值额外 %6d B (预算 %d)  对朴素 %5.1fx"
      % (wide_mem, WIDE_BUDGET, naive_dt / wide_dt))
print("宽放/紧凑 吞吐比 %.2fx（要求 >= 2.0），两档输出逐位一致：%s"
      % (tight_dt / wide_dt, tight_rec == wide_rec))
