# -*- coding: utf-8 -*-
"""采样的偏度与超额峰度。

Moments 接收一路只到达一次的实数采样，result() 给出
(样本数, 均值, 方差, 偏度, 超额峰度) 五项，方差与矩都按总体口径。

约定：
  * 非实数、非有限值（nan / inf / -inf）一律拒绝，且不得改动已累积的结果；
  * 样本数不足 2 时 result() 抛 ValueError；
  * 全部样本相同（方差为 0）时偏度与超额峰度都取 0.0。
"""


class MomentError(ValueError):
    """采样非法或样本不足。"""


class Moments(object):
    def __init__(self):
        raise NotImplementedError

    def update(self, values):
        """吃进一批采样，返回本批被拒绝的条数。"""
        raise NotImplementedError

    def result(self):
        """返回 (n, 均值, 方差, 偏度, 超额峰度)。"""
        raise NotImplementedError
