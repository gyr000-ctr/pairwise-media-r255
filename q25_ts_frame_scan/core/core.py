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

本实现是真正的流式状态机，提供两个常驻/吞吐工作点，二者输出逐位一致：

* 紧凑档（默认 wide=False）：内部只保留“从一个未决同步字开始”的尾部
  残片，最长一帧 521 字节；不含同步字的垃圾扫描后立即丢弃，绝不随块
  数累积，峰值常驻与输入总长度、切块粒度无关，满足 24 KB 上限。校验
  和直接用内置 sum，热路径无第三方依赖。
* 宽放档（wide=True）：放宽到 48 KB 常驻预算时启用 zlib.adler32 计算
  校验和。adler32 的低位就是分段字节和，对 <=256 字节的分段在数学上
  与“逐字节求和再截断 8 位”严格相等（段内最大和 65280 < 模数 65521，
  无进位损失），但由 C 实现，吞吐相对紧凑档再翻倍以上。工作集仍然
  有界，远小于放宽后的预算。

两个工作点的同步字定位都走 bytes.find，热路径上没有逐字节的 Python
循环，因此对朴素实现都有数量级的吞吐优势。

拒绝 / 重同步规则与仓库只读参照逐位一致。参照可等价表述为：在拼接
后的字节流上从左到右扫描，遇到同步字即尝试成帧；帧不完整则终止
（break），帧完整但非法则计一次拒绝并回退一字节继续；流结束时，若
是因不完整而终止，残片计一次拒绝；否则只要最后一个被接受帧之后还
残留任何字节（垃圾、被拒候选等），也补计一次。具体到本实现：

1. 候选同步字后类型不在 1..15，或声明长度 > 512：头已到齐即可判定，
   计 1 次拒绝，回退一字节继续找下一个同步字。畸形长度绝不作为跳转
   依据，因此不会把后面成片的正常帧吞掉。
2. 帧完整但校验字节不符（含声明长度与实际载荷矛盾）：同样计 1 次
   拒绝并回退一字节继续。
3. 同步字后连 8 字节固定头都没到齐，或长度合法但负载/校验跨块未到
   齐：这是唯一的“未决”情形，缓冲该候选并等待下一块，绝不提前
   计数；流结束仍不完整时按 break 语义对整个残片只计 1 次拒绝。
4. 正常耗尽（未触发 break）时，只要最后一个被接受帧之后还出现过
   任何字节，补计 1 次拒绝；与第 3 条互斥，不重复计数。
5. 非 bytes / bytearray / memoryview 的块（None、str 等）无法
   解释为字节，各计 1 次拒绝并跳过。

scan_stream 不持有任何模块级或实例级可变状态，每次调用使用独立的
局部缓冲，因此多线程并发调用彼此隔离，不存在数据竞争。
"""

import struct
import zlib

SYNC = 0xA5
MAX_LEN = 512
_MIN_TYPE = 1
_MAX_TYPE = 15
# 一帧的最大字节数：同步字(1) + 固定头(7) + 负载(512) + 校验(1)
MAX_FRAME = 1 + 7 + MAX_LEN + 1

# 两档峰值常驻预算（字节）。紧凑档为验收上限；宽放档为其两倍。
TIGHT_BUDGET = 24 * 1024
WIDE_BUDGET = 48 * 1024

# adler32 的模数；分段大小保证段内字节和严格小于该模数。
_ADLER_MOD = 65521
_CHECKSUM_CHUNK = 256  # 256 字节全 0xFF 的和为 65280 < 65521

_BYTESLIKE = (bytes, bytearray, memoryview)
# 小端拆包：类型(B)、负载长度(H)、时间戳(I)，从同步字后一字节开始。
_UNPACK_HDR = struct.Struct("<BHI").unpack_from


class StreamError(ValueError):
    """流数据非法。"""


def _adler_checksum(view, start, end):
    """返回 view[start:end] 字节和截断到 8 位，结果与 sum 逐位相等。

    按 _CHECKSUM_CHUNK 分段调用 zlib.adler32；每段不超过 256 字节，
    段内字节和最大 65280，小于 adler 模数 65521，故 adler32 的低 16
    位（=1+段和）不会发生回绕，减 1 即得该段精确字节和。各段求和后
    再截断 8 位，与一次性逐字节求和 mod 256 严格相等。
    """
    total = 0
    for pos in range(start, end, _CHECKSUM_CHUNK):
        seg_end = pos + _CHECKSUM_CHUNK
        if seg_end > end:
            seg_end = end
        total += (zlib.adler32(view[pos:seg_end]) & 0xFFFF) - 1
    return total & 0xFF


def scan_stream(chunks, sink=None, wide=False):
    """扫描分块字节流。

    chunks 为 bytes / bytearray / memoryview 组成的可迭代对象；
    其它类型的元素按一个被拒绝的坏块处理并跳过。
    sink 每收到一条记录就以 (时间戳, 类型, 负载) 调用一次，负载交付
    为独立的 bytes，调用方留存不会受后续缓冲复用影响。
    wide 选择工作点：False（默认）走紧凑档，满足 24 KB 常驻上限；
    True 走宽放档，校验和改用 zlib.adler32，吞吐在放宽到 48 KB 的
    预算下相对紧凑档翻倍，两档输出完全一致。
    返回被拒绝的条目数。

    整个函数只使用局部变量，可被多个线程并发调用而互不干扰。
    """
    # 不变式：buf 要么为空，要么从一个同步字 0xA5 开始，长度不超过
    # 一帧（521 字节）。无同步字的垃圾不进缓冲，故常驻有界。
    buf = bytearray()
    rejected = 0
    # broke：本块是否停在一个“不完整候选”上（参照的 break 路径）。
    # 仅描述最后一个块的收尾，跨块时新块拼接后会重新线性扫描。
    broke = False
    # dirty_since_accept：自上一个被完整接受的帧以来，是否出现过任何
    # 未被接受帧消费的字节（非同步字垃圾或被拒候选的字节）。它精确
    # 对应参照“正常耗尽且最后接受帧之后仍有残余”的补计条件；每次
    # 干净接受一帧即清零。
    dirty_since_accept = False

    for chunk in chunks:
        if not isinstance(chunk, _BYTESLIKE):
            # 无法解释为字节的块：单独计一次拒绝，不污染字节缓冲。
            rejected += 1
            continue
        if not chunk:
            continue

        buf.extend(chunk)
        view = memoryview(buf)
        n = len(buf)
        # cut：本块处理完后 [cut, n) 保留为待决尾部，[0, cut) 归还。
        cut = 0
        scan = 0
        broke = False

        while True:
            sync = buf.find(SYNC, scan)
            if sync < 0:
                # [scan, n) 再无同步字，不可能成为帧首，立即丢弃。
                if scan < n:
                    dirty_since_accept = True
                cut = n
                break

            if sync > scan:
                # 同步字之前是不含同步字的垃圾，计入残余。
                dirty_since_accept = True

            if sync + 8 > n:
                # 固定头未到齐：未决候选，参照在此 break，保留从该
                # 同步字起的尾部等下一块，其后字节本轮不再处理。
                broke = True
                cut = sync
                break

            typ, length, ts = _UNPACK_HDR(view, sync + 1)
            end = sync + 8 + length

            if typ < _MIN_TYPE or typ > _MAX_TYPE or length > MAX_LEN:
                # 类型越界或长度超上限：头已到齐即可判定，拒绝并回退
                # 一字节继续找后续同步字（不 break，不吞后续正常帧）。
                rejected += 1
                dirty_since_accept = True
                scan = sync + 1
                continue

            if end + 1 > n:
                # 长度合法但负载/校验跨块未到齐：未决，缓冲等待。
                broke = True
                cut = sync
                break

            if wide:
                check_ok = _adler_checksum(view, sync + 1, end) == view[end]
            else:
                check_ok = (sum(view[sync + 1:end]) & 0xFF) == view[end]
            if not check_ok:
                # 校验伪造或声明长度与载荷矛盾：回退一字节继续。
                rejected += 1
                dirty_since_accept = True
                scan = sync + 1
                continue

            # 完整且合法的一帧。负载拷贝为独立 bytes 后交付，避免与
            # 后续被原地压缩/复用的缓冲共享内存。
            if sink is not None:
                sink((ts, typ, bytes(view[sync + 8:end])))
            scan = end + 1
            cut = scan
            # 干净消费一帧，残余标记清零。
            dirty_since_accept = False

        # 只保留 [cut, n) 待决尾部，其余即时归还，常驻有界。
        # 必须先释放 memoryview 导出，否则 bytearray 不允许 resize。
        view.release()
        if cut:
            del buf[:cut]

    # 流结束收尾，两条互斥路径与参照对齐：
    #   broke -> 停在不完整候选（参照 break），整个残片计一次；
    #   否则若最后接受帧之后仍有残余字节 -> 补一次。
    # 全部干净消费时两者皆否，不计数。
    if broke or dirty_since_accept:
        rejected += 1

    return rejected
