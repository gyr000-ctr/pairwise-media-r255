# -*- coding: utf-8 -*-
import os
import sys
import time
import tracemalloc

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import cases
from core import Moments

samples = cases.bench_samples()
data = iter(samples)
tracemalloc.start()
base = tracemalloc.get_traced_memory()[0]
box = Moments()
box.update(data)
got = box.result()
cur, peak = tracemalloc.get_traced_memory()
tracemalloc.stop()

t0 = time.perf_counter()
mom = Moments()
mom.update(iter(samples))
mom.result()
t1 = time.perf_counter()

naive = cases.baseline_summary(samples)
print("样本数", got[0])
print("均值 %.9f" % got[1])
print("方差 %.9f" % got[2])
print("偏度 %.12f" % got[3])
print("超额峰度 %.12f" % got[4])
print("朴素实现偏度 %.12f" % naive[3])
print("朴素实现超额峰度 %.12f" % naive[4])
print("峰值额外内存", peak - base, "字节")
print("耗时 %.4f 秒" % (t1 - t0))
print("每采样 %.1f 纳秒" % ((t1 - t0) / len(samples) * 1e9))
