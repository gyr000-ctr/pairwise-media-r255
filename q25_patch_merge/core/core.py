# -*- coding: utf-8 -*-
"""记录修补合并。

base 为记录列表，每条是 (rid, ((fid, value), ...))，字段按 fid 升序。
补丁是 (seq, rid, fid, value)，表示把 rid 的 fid 字段改成 value：

    seq    0 .. 2**31-1，越大越新
    value  0 .. 2**32-1

最终值取该字段上 seq 最大的补丁；同一字段上 seq 相同的两个不同取值
视为冲突，该字段回落到 base 的取值。合并结果与补丁的到达顺序、
重复次数无关。返回 (rows, rejected)。
"""


class PatchError(ValueError):
    """补丁非法。"""


def merge_patches(base, patches):
    """返回 (rows, rejected)。"""
    raise NotImplementedError
