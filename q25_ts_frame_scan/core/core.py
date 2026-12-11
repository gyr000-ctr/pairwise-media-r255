# -*- coding: utf-8 -*-
"""媒体旁路采集流的分帧扫描。

线格式（一帧，字节序为小端）：

    偏移 0          同步字 0xA5
    偏移 1          记录类型，合法范围 1..15
    偏移 2..3       负载长度 L，16 位，0..512
    偏移 4..7       时间戳，32 位
    偏移 8..8+L     负载
    偏移 8+L        校验字节 = 偏移 1..7+L 的字节和截断到 8 位

一条流由若干帧首尾相接组成，上游可能把它按任意粒度切块后重放。
"""


class StreamError(ValueError):
    """流数据非法。"""


def scan_stream(chunks, sink=None):
    """扫描分块字节流。

    chunks 为 bytes / bytearray / memoryview 组成的可迭代对象；
    sink 每收到一条记录就以 (时间戳, 类型, 负载) 调用一次。
    返回被拒绝的条目数。
    """
    raise NotImplementedError
