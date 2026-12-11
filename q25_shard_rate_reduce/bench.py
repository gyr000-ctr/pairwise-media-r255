# -*- coding: utf-8 -*-
import os
import sys
import time
import tracemalloc

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import cases
from core import reduce_shards

events = cases.big_events()
tracemalloc.start()
base = tracemalloc.get_traced_memory()[0]
rows, rejected = reduce_shards(iter(events))
cur, peak = tracemalloc.get_traced_memory()
tracemalloc.stop()

ev = cases.timing_events()
t0 = time.perf_counter()
cases.baseline_reduce(ev)
t1 = time.perf_counter()
reduce_shards(ev)
t2 = time.perf_counter()

print("事件条数", len(events))
print("key 数", len(rows))
print("拒绝条数", rejected)
print("峰值额外内存", peak - base, "字节")
print("朴素实现耗时 %.4f 秒" % (t1 - t0))
print("本实现耗时 %.4f 秒" % (t2 - t1))
print("相对朴素实现 %.1f 倍" % ((t1 - t0) / max(t2 - t1, 1e-9)))
