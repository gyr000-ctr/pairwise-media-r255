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

_MAX_SEQ = 2147483647
_MAX_VALUE = 4294967295


class PatchError(ValueError):
    """补丁非法。"""


def merge_patches(base, patches):
    """返回 (rows, rejected)。

    合并状态全部落在以 (rid, fid) 为键的单元格上：每个单元格只记
    当前最大 seq、该 seq 下的取值以及是否冲突。补丁流可以是任意可
    迭代对象，按条消费，不缓存整条流，因此常驻与补丁条数无关，
    乱序与重复重放只改变单元格里的 seq/取值，不改变最终结果。

    非法补丁（非四元组、非整数、seq 越界、value 越界、rid 不在基准
    表、fid 不在该记录、构造不完整）逐条拒绝并计入 rejected，绝不
    让其影响已合并的状态；之后继续处理。
    """
    # 为基准表的每个单元格分配一个连续编号，合并状态存在平铺数组里，
    # 避免为每个单元格再挂一个状态对象。
    cell_index = {}
    seqs = []
    vals = []
    conflict = []
    for rid, fields in base:
        sub = {}
        for fid, value in fields:
            sub[fid] = len(seqs)
            seqs.append(-1)
            vals.append(value)
            conflict.append(False)
        cell_index[rid] = sub

    rejected = 0
    get_cells = cell_index.get
    for patch in patches:
        try:
            if type(patch) is not tuple or len(patch) != 4:
                rejected += 1
                continue
            seq, rid, fid, value = patch
            if (type(seq) is not int or type(rid) is not int
                    or type(fid) is not int or type(value) is not int):
                rejected += 1
                continue
            if seq < 0 or seq > _MAX_SEQ or value < 0 or value > _MAX_VALUE:
                rejected += 1
                continue
            sub = get_cells(rid)
            if sub is None:
                rejected += 1
                continue
            i = sub.get(fid)
            if i is None:
                rejected += 1
                continue
            if seq > seqs[i]:
                seqs[i] = seq
                vals[i] = value
                conflict[i] = False
            elif seq == seqs[i]:
                if value != vals[i]:
                    conflict[i] = True
        except TypeError:
            # 无法哈希或不可比较的补丁一律拒绝，状态不受影响。
            rejected += 1

    rows = []
    for rid, fields in base:
        sub = cell_index[rid]
        out = []
        for fid, base_value in fields:
            i = sub[fid]
            out.append((fid, base_value if conflict[i] else vals[i]))
        rows.append((rid, tuple(out)))
    return rows, rejected
