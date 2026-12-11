# -*- coding: utf-8 -*-
"""分片倍率归约。

事件形如 (key, weight, num, den)，表示某分片对某 key 上报
「权重 weight、倍率 num/den」。取值范围：

    key    0 .. 2**31-1
    weight 1 .. 2**20
    num    0 .. 2**32-1
    den    1 .. 2**32-1

归约结果按 key 升序，每行为 (key, 约分后的分子, 约分后的分母, 双精度值)。
"""


class RateError(ValueError):
    """事件非法。"""


def reduce_shards(events):
    """返回 (rows, rejected)。"""
    raise NotImplementedError
