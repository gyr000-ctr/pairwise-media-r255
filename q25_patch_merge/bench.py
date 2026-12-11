# -*- coding: utf-8 -*-
import os
import sys
import time
import tracemalloc

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import cases
from core import merge_patches

base = cases.big_base()
patches = cases.big_patches()
tracemalloc.start()
mark = tracemalloc.get_traced_memory()[0]
rows, rejected = merge_patches(base, iter(patches))
cur, peak = tracemalloc.get_traced_memory()
tracemalloc.stop()

tb_base = cases.timing_base()
tb_patches = cases.timing_patches()
t0 = time.perf_counter()
cases.baseline_merge(tb_base, tb_patches)
t1 = time.perf_counter()
merge_patches(tb_base, tb_patches)
t2 = time.perf_counter()

print("补丁条数", len(patches))
print("记录条数", len(rows))
print("拒绝条数", rejected)
print("峰值额外内存", peak - mark, "字节")
print("朴素实现耗时 %.4f 秒" % (t1 - t0))
print("本实现耗时 %.4f 秒" % (t2 - t1))
print("相对朴素实现 %.1f 倍" % ((t1 - t0) / max(t2 - t1, 1e-9)))
