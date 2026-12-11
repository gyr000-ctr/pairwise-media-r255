# -*- coding: utf-8 -*-
import os
import sys
import time
import tracemalloc

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import cases
from core import scan_stream

data = cases.mem_stream()


def feed():
    for i in range(0, len(data), 4096):
        yield data[i:i + 4096]


tracemalloc.start()
base = tracemalloc.get_traced_memory()[0]
records = []
scan_stream(feed(), records.append)
cur, peak = tracemalloc.get_traced_memory()
tracemalloc.stop()

chunks = cases.timing_chunks()
t0 = time.perf_counter()
cases.baseline_scan(chunks)
t1 = time.perf_counter()
scan_stream(chunks, lambda rec: None)
t2 = time.perf_counter()

print("输入字节数", len(data))
print("记录条数", len(records))
print("峰值额外内存", peak - base, "字节")
print("朴素实现耗时 %.4f 秒" % (t1 - t0))
print("本实现耗时 %.4f 秒" % (t2 - t1))
print("相对朴素实现 %.1f 倍" % ((t1 - t0) / max(t2 - t1, 1e-9)))
