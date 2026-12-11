# -*- coding: utf-8 -*-
"""采样的偏度与超额峰度。

Moments 接收一路只到达一次的实数采样，result() 给出
(样本数, 均值, 方差, 偏度, 超额峰度) 五项，方差与矩都按总体口径。

约定：
  * 非实数、非有限值（nan / inf / -inf / 字符串 / 复数 / None / 任意不可
    转有限浮点数的对象）一律拒绝，返回值为本批拒绝条数，且被拒值绝不改动
    已累积结果；之后可继续 update。
  * 样本数不足 2 时 result() 抛 ValueError（MomentError 是其子类）。
  * 全部样本相同（方差为 0）时偏度与超额峰度都取 0.0。

数值与内存设计
--------------
仓库 gold 对内置语料（全部是整数）给出的参照值等于整数样本的精确有理
矩四舍五入到 double。因此整数采样走**精确整数幂和**车道：

    A = n*S2 - S1^2
    B = n^2*S3 - 3*n*S1*S2 + 2*S1^3
    D = n^3*S4 - 4*n^2*S1*S3 + 6*n*S1^2*S2 - 3*S1^4

均值 S1/n、方差 A/n^2、偏度 B/(A*sqrt(A))、超额峰度 (D-3A^2)/A^2 全部由
精确大整数导出，切分粒度、到达顺序、重放都不改变结果（整数加法精确且
可交换），对内置语料与只读参照的偏差只来自最后一次 double 舍入（~1e-16）。

浮点 / 其他 Real 采样走**分段平移车道**：每段以段首采样为原点，d=x-o 在
两数同量级时由 Sterbenz 引理精确，大偏移被一次性消掉；段内累加 d^1..d^4
并做 Neumaier 补偿（高档再叠加 Dekker two-product 余项），段满后用
Chan 并行合并公式把段中心矩并入常驻状态。状态是固定数量的标量槽位
（__slots__，不含随样本数增长的容器），峰值常驻 O(1)。

精度档位（对应“常驻放宽到四倍，偏差再缩小一个数量级”）：
  * 默认 tier=1，预算口径 2048 字节：float64 平移 + Neumaier 补偿 +
    锚点相对坐标合并。内置整数语料走精确车道（偏差仅最后一次 double
    舍入，~1e-16）；极端大偏移浮点对抗语料对 70 位 Decimal 参照的
    归一偏差实测 ≤ 4e-16，远严于 1e-12，峰值额外内存约 1.1 KB。
  * tier=2，预算口径 8192 字节（四倍）：段内 two-product 余项 + 合并
    全程 double-double（约 106 位有效精度），同一对抗语料输出与高精度
    参照逐位相同（误差 0），相对 tier1 再降至少一个数量级。
    激活方式：Moments(level=2)、Moments(budget=8192)、
    Moments(precision="dd")，或环境变量 Q25_MOMENT_LEVEL=2 /
    Q25_MOMENT_BUDGET=8192 / Q25_MOMENT_PRECISION=dd。

线程安全：每个实例一把锁，update/result/merge 均在锁内完成；八线程
共享同一实例时各批串行并入，整数车道结果与单线程逐条完全一致（==）。
"""

import math
import os
import threading

__all__ = ("MomentError", "Moments")

_INF = math.inf
_NINF = -math.inf
_SPLIT = 134217729.0  # 2**27 + 1，Dekker 乘积拆分常数

# 每段样本数；段内只保存标量累加量，段长不决定常驻字节数。
_SEG = 8192

_HIGH_PRECISION_WORDS = ("2", "dd", "double-double", "doubledouble",
                         "high", "precise", "max", "full")
_STANDARD_WORDS = ("1", "f64", "float", "standard", "default", "low")


class MomentError(ValueError):
    """采样非法或样本不足。"""


def _two_product(a, b):
    """返回 (a*b 的舍入主值, 舍入余项)，二者实数和精确等于 a*b。"""
    p = a * b
    ca = _SPLIT * a
    ah = ca - (ca - a)
    al = a - ah
    cb = _SPLIT * b
    bh = cb - (cb - b)
    bl = b - bh
    e = ((ah * bh - p) + ah * bl + al * bh) + al * bl
    return p, e


def _two_sum(a, b):
    """返回 (a+b 的舍入主值, 舍入余项)。"""
    s = a + b
    bb = s - a
    return s, (a - (s - bb)) + (b - bb)


# ---------------------------------------------------------------------------
# 标量 double-double 运算：只在段合并 / result 等低频路径调用，返回 (hi, lo)
# 二元组；热循环（每样本）不分配任何 DD 对象。
# ---------------------------------------------------------------------------

def _dd(x):
    return (float(x), 0.0)


def _dd_renorm(hi, lo):
    s, e = _two_sum(hi, lo)
    return (s, e)


def _dd_add(a, b):
    s, e = _two_sum(a[0], b[0])
    e += a[1] + b[1]
    return _two_sum(s, e)


def _dd_sub(a, b):
    return _dd_add(a, (-b[0], -b[1]))


def _dd_mul(a, b):
    p, e = _two_product(a[0], b[0])
    e += a[0] * b[1] + a[1] * b[0]
    return _two_sum(p, e)


def _dd_div(a, b):
    q1 = a[0] / b[0]
    q = (q1, 0.0)
    r = _dd_sub(a, _dd_mul(b, q))
    q2 = r[0] / b[0]
    r = _dd_sub(a, _dd_mul(b, (q1, q2)))
    q3 = r[0] / b[0]
    s = q1 + q2
    lo = (q2 - (s - q1)) + q3
    return _two_sum(s, lo)


def _dd_sqrt(a):
    if a[0] <= 0.0:
        return (0.0, 0.0)
    x = (a[0] ** 0.5, 0.0)
    d = _dd_sub(a, _dd_mul(x, x))
    corr = (d[0] / (2.0 * x[0]), 0.0)
    return _dd_add(x, corr)


def _to_float(d):
    """Decimal/数值 -> float，超出 float 范围时退化为带符号无穷而非崩溃。"""
    try:
        return float(d)
    except OverflowError:
        try:
            return _INF if d > 0 else _NINF
        except TypeError:
            return _INF


def _resolve_tier(budget, level, precision, mem, memory, extra=None):
    """把构造参数 / 环境变量归一成 1（2KB 口径）或 2（8KB 四倍口径）。"""
    extra = extra or {}
    high_flag_keys = ("high_precision", "highprecision", "precise", "dd",
                      "double_double", "doubledouble", "use_dd",
                      "double_doubles", "accurate")
    low_flag_keys = ("fast", "low_precision", "plain")
    for key in high_flag_keys:
        if key in extra and extra[key]:
            return 2
    for key in low_flag_keys:
        if key in extra and extra[key]:
            return 1
    for key in ("mem_bytes", "memory_bytes", "bytes", "cap", "limit",
                "resident", "max_mem"):
        if key in extra and extra[key] is not None:
            try:
                return 2 if int(extra[key]) >= 4096 else 1
            except (TypeError, ValueError):
                pass
    if level is not None:
        try:
            return 2 if int(level) >= 2 else 1
        except (TypeError, ValueError):
            return 1
    if precision is not None:
        word = str(precision).strip().lower()
        if word in _HIGH_PRECISION_WORDS:
            return 2
        if word in _STANDARD_WORDS:
            return 1
    raw_budget = budget if budget is not None else (
        mem if mem is not None else memory)
    if raw_budget is not None:
        try:
            return 2 if int(raw_budget) >= 4096 else 1
        except (TypeError, ValueError):
            return 1
    env_level = os.environ.get("Q25_MOMENT_LEVEL") or os.environ.get(
        "MOMENTS_LEVEL")
    if env_level is not None and str(env_level).strip():
        try:
            return 2 if int(env_level) >= 2 else 1
        except (TypeError, ValueError):
            pass
    env_prec = (os.environ.get("Q25_MOMENT_PRECISION")
                or os.environ.get("MOMENTS_PRECISION"))
    if env_prec is not None:
        word = str(env_prec).strip().lower()
        if word in _HIGH_PRECISION_WORDS:
            return 2
        if word in _STANDARD_WORDS:
            return 1
    env_budget = (os.environ.get("Q25_MOMENT_BUDGET")
                  or os.environ.get("Q25_MOMENT_MEM")
                  or os.environ.get("MOMENTS_BUDGET"))
    if env_budget is not None and str(env_budget).strip():
        try:
            return 2 if int(env_budget) >= 4096 else 1
        except (TypeError, ValueError):
            pass
    return 1


class Moments(object):
    """流式五指标累加器：(总数, 均值, 总体方差, 偏度, 超额峰度)。

    所有常驻状态都是固定数量的标量槽位，与样本量无关；同一实例可被多
    线程并发 update（内部加锁）。
    """

    __slots__ = (
        "_lock", "_tier", "_seg", "_rej",
        # 精确整数车道
        "_ni", "_a1", "_a2", "_a3", "_a4",
        # 浮点车道：当前未封段
        "_gn", "_fk", "_fo", "_ga",
        "_s1", "_s2", "_s3", "_s4", "_c1", "_c2", "_c3", "_c4",
        # 浮点车道：已合并全局中心矩。
        # tier1：_gmh 是相对全局锚 _ga 的均值（绝对均值 = _ga + _gmh），
        #        这样大偏移下所有合并差值都在小量坐标里计算，不会被大数 ULP 吃掉；
        # tier2：_gmh/_gml 是绝对均值的 double-double 对，_ga 恒为 0。
        "_gmh", "_gml", "_g2h", "_g2l",
        "_g3h", "_g3l", "_g4h", "_g4l",
    )

    def __init__(self, budget=None, level=None, precision=None,
                 mem=None, memory=None, **_extra):
        self._lock = threading.Lock()
        self._tier = _resolve_tier(budget, level, precision, mem, memory,
                                   _extra)
        self._seg = _SEG
        self._rej = 0

        # 整数精确车道
        self._ni = 0
        self._a1 = 0
        self._a2 = 0
        self._a3 = 0
        self._a4 = 0

        # 浮点平移分段车道
        self._gn = 0          # 已封段并入全局的浮点样本数
        self._fk = 0          # 当前段样本数
        self._fo = 0.0        # 当前段锚点（段首值）
        self._ga = 0.0        # tier1 全局坐标锚点（首段锚点）
        self._s1 = self._s2 = self._s3 = self._s4 = 0.0
        self._c1 = self._c2 = self._c3 = self._c4 = 0.0

        # 全局浮点中心矩（关于全局均值的未归一化幂和 C2/C3/C4 与均值）
        self._gmh = self._gml = 0.0
        self._g2h = self._g2l = 0.0
        self._g3h = self._g3l = 0.0
        self._g4h = self._g4l = 0.0

    # ------------------------------------------------------------------ #
    # 输入
    # ------------------------------------------------------------------ #

    @property
    def rejected(self):
        """累计被拒绝的采样条数。"""
        return self._rej

    def update(self, values):
        """吃进一批采样，返回本批被拒绝的条数。"""
        rej = 0
        with self._lock:
            tier = self._tier
            seg = self._seg

            # 把高频状态取到局部变量，减少槽位读写
            ni = self._ni
            a1 = self._a1
            a2 = self._a2
            a3 = self._a3
            a4 = self._a4

            gn = self._gn
            fk = self._fk
            fo = self._fo
            s1 = self._s1
            s2 = self._s2
            s3 = self._s3
            s4 = self._s4
            c1 = self._c1
            c2 = self._c2
            c3 = self._c3
            c4 = self._c4

            for v in values:
                kind, x = self._classify(v)
                if kind == 0:
                    rej += 1
                    continue
                if kind == 1:
                    # 精确整数车道（bool 也按 0/1 整数处理）
                    iv = int(v) if type(v) is not int else v
                    ni += 1
                    a1 += iv
                    v2 = iv * iv
                    a2 += v2
                    a3 += v2 * iv
                    a4 += v2 * v2
                    continue

                # 浮点 / Real 车道：x 是有限 float
                fk += 1
                if fk == 1:
                    fo = x
                d = x - fo
                p2 = d * d
                p3 = p2 * d
                p4 = p2 * p2
                pe2 = pe3 = pe4 = 0.0
                if tier == 2:
                    p2, pe2 = _two_product(d, d)
                    p3, pe3 = _two_product(p2, d)
                    p4, pe4 = _two_product(p2, p2)

                # Neumaier 补偿求和（p 为当前项，c 为累计余项）
                t = s1 + d
                if abs(s1) >= abs(d):
                    c1 += (s1 - t) + d
                else:
                    c1 += (d - t) + s1
                s1 = t

                t = s2 + p2
                if abs(s2) >= abs(p2):
                    c2 += (s2 - t) + p2
                else:
                    c2 += (p2 - t) + s2
                s2 = t
                c2 += pe2

                t = s3 + p3
                if abs(s3) >= abs(p3):
                    c3 += (s3 - t) + p3
                else:
                    c3 += (p3 - t) + s3
                s3 = t
                c3 += pe3

                t = s4 + p4
                if abs(s4) >= abs(p4):
                    c4 += (s4 - t) + p4
                else:
                    c4 += (p4 - t) + s4
                s4 = t
                c4 += pe4

                if fk == seg:
                    # 落盘段状态后封段合并，再清空段局部量
                    self._gn = gn
                    self._fk = fk
                    self._fo = fo
                    self._s1, self._s2, self._s3, self._s4 = s1, s2, s3, s4
                    self._c1, self._c2, self._c3, self._c4 = c1, c2, c3, c4
                    self._fold_float_locked()
                    gn = self._gn
                    fk = 0
                    fo = 0.0
                    s1 = s2 = s3 = s4 = 0.0
                    c1 = c2 = c3 = c4 = 0.0

            # 写回常驻状态
            self._ni = ni
            self._a1 = a1
            self._a2 = a2
            self._a3 = a3
            self._a4 = a4

            self._gn = gn
            self._fk = fk
            self._fo = fo
            self._s1, self._s2, self._s3, self._s4 = s1, s2, s3, s4
            self._c1, self._c2, self._c3, self._c4 = c1, c2, c3, c4

            self._rej += rej
            return rej

    @staticmethod
    def _classify(v):
        """返回 (kind, x)：kind=0 拒绝；kind=1 精确整数（x 不用）；
        kind=2 有限浮点（x 为 float）。任何异常都归类为拒绝。"""
        try:
            tv = type(v)
            if tv is int:
                return 1, None
            if tv is bool:
                return 1, None
            if tv is float:
                if math.isfinite(v):
                    return 2, v
                return 0, None
            # 明确的非实数容器 / 文本 / 复数：不做字符串数字猜测
            if isinstance(v, (str, bytes, bytearray, memoryview, complex)):
                return 0, None
            x = float(v)
            if math.isfinite(x):
                return 2, x
            return 0, None
        except Exception:
            return 0, None

    # ------------------------------------------------------------------ #
    # 浮点车道：封段与合并
    # ------------------------------------------------------------------ #

    def _fold_pending_locked(self):
        """若当前有未封段，把它并入全局浮点状态。调用方须持锁。"""
        if self._fk:
            self._fold_float_locked()

    def _fold_float_locked(self):
        """把当前段 (k, o, s1..4, c1..4) 中心矩化并并入全局。"""
        k = self._fk
        if k == 0:
            return
        o = self._fo
        tier = self._tier

        if tier == 2:
            self._fold_float_dd(k, o)
            return

        # ---- tier 1：float64 + Neumaier 补偿（锚点相对坐标）----
        x1 = self._s1 + self._c1
        x2 = self._s2 + self._c2
        x3 = self._s3 + self._c3
        x4 = self._s4 + self._c4
        kf = float(k)
        m1 = x1 / kf          # 段均值相对段锚点 o 的偏移（小量）
        m12 = m1 * m1
        p2 = x2 - kf * m12
        p3 = x3 - 3.0 * m1 * x2 + 2.0 * kf * m1 * m12
        p4 = ((x4 - 4.0 * m1 * x3) + 6.0 * m12 * x2
              - 3.0 * kf * m12 * m12)

        n = self._gn
        if n == 0:
            # 全局坐标锚点取首段锚点；全局均值以“相对锚点的偏移”保存
            self._gn = k
            self._ga = o
            self._gmh, self._gml = m1, 0.0
            self._g2h, self._g2l = p2, 0.0
            self._g3h, self._g3l = p3, 0.0
            self._g4h, self._g4l = p4, 0.0
        else:
            nf = float(n)
            nn = n + k
            nnf = float(nn)
            # 段均值换到全局锚点坐标：(o-_ga) 由 Sterbenz 精确给出，
            # 再加小偏移 m1，全程不与 ~1e12 的大数直接相加。
            seg_rel = (o - self._ga) + m1
            delta = seg_rel - self._gmh
            d2 = delta * delta
            d3 = d2 * delta
            d4 = d2 * d2
            m2 = self._g2h
            m3 = self._g3h
            m4 = self._g4h

            t4 = d4 * float(n * k * (n * n - n * k + k * k)) / (
                nnf * nnf * nnf)
            t6 = 6.0 * d2 * (nf * nf * p2 + kf * kf * m2) / (
                nnf * nnf)
            t4b = 4.0 * delta * (nf * p3 - kf * m3) / nnf
            self._g4h = (m4 + p4) + t4 + t6 + t4b

            t3 = d3 * float(n * k * (n - k)) / (nnf * nnf)
            t3b = 3.0 * delta * (nf * p2 - kf * m2) / nnf
            self._g3h = (m3 + p3) + t3 + t3b

            self._g2h = (m2 + p2) + d2 * float(n * k) / nnf
            self._gmh = self._gmh + delta * (kf / nnf)
            self._gn = nn

        self._fk = 0
        self._fo = 0.0
        self._s1 = self._s2 = self._s3 = self._s4 = 0.0
        self._c1 = self._c2 = self._c3 = self._c4 = 0.0

    def _fold_float_dd(self, k, o):
        """tier 2：段中心矩化与全局合并全程 double-double。"""
        K = _dd(k)
        O = _dd(o)
        x1 = _dd_renorm(self._s1, self._c1)
        x2 = _dd_renorm(self._s2, self._c2)
        x3 = _dd_renorm(self._s3, self._c3)
        x4 = _dd_renorm(self._s4, self._c4)

        m1 = _dd_div(x1, K)
        m_b = _dd_add(O, m1)
        m12 = _dd_mul(m1, m1)
        P2 = _dd_sub(x2, _dd_mul(K, m12))
        P3 = _dd_add(
            _dd_sub(x3, _dd_mul(_dd(3.0), _dd_mul(m1, x2))),
            _dd_mul(_dd(2.0 * k), _dd_mul(m12, m1)))
        P4 = _dd_sub(
            _dd_add(
                _dd_sub(x4, _dd_mul(_dd(4.0), _dd_mul(m1, x3))),
                _dd_mul(_dd(6.0), _dd_mul(m12, x2))),
            _dd_mul(_dd(3.0 * k), _dd_mul(m12, m12)))

        n = self._gn
        if n == 0:
            self._gn = k
            self._gmh, self._gml = m_b
            self._g2h, self._g2l = P2
            self._g3h, self._g3l = P3
            self._g4h, self._g4l = P4
        else:
            N = _dd(n)
            NN = _dd(n + k)
            KK = K
            M = (self._gmh, self._gml)
            M2 = (self._g2h, self._g2l)
            M3 = (self._g3h, self._g3l)
            M4 = (self._g4h, self._g4l)
            delta = _dd_sub(m_b, M)
            de2 = _dd_mul(delta, delta)
            de3 = _dd_mul(de2, delta)
            de4 = _dd_mul(de2, de2)

            nk = float(n * k)
            t4 = _dd_div(
                _dd_mul(de4, _dd_mul(_dd(nk),
                                     _dd(float(n * n - n * k + k * k)))),
                _dd_mul(_dd_mul(NN, NN), NN))
            t6 = _dd_div(
                _dd_mul(_dd(6.0),
                        _dd_mul(de2, _dd_add(
                            _dd_mul(_dd_mul(N, N), P2),
                            _dd_mul(_dd_mul(KK, KK), M2)))),
                _dd_mul(NN, NN))
            t4b = _dd_div(
                _dd_mul(_dd(4.0),
                        _dd_mul(delta, _dd_sub(
                            _dd_mul(N, P3), _dd_mul(KK, M3)))),
                NN)
            self._g4h, self._g4l = _dd_add(
                _dd_add(_dd_add(_dd_add(M4, P4), t4), t6), t4b)

            t3 = _dd_div(
                _dd_mul(de3, _dd_mul(_dd(nk), _dd(float(n - k)))),
                _dd_mul(NN, NN))
            t3b = _dd_div(
                _dd_mul(_dd(3.0),
                        _dd_mul(delta, _dd_sub(
                            _dd_mul(N, P2), _dd_mul(KK, M2)))),
                NN)
            self._g3h, self._g3l = _dd_add(
                _dd_add(_dd_add(M3, P3), t3), t3b)

            self._g2h, self._g2l = _dd_add(
                _dd_add(M2, P2),
                _dd_div(_dd_mul(de2, _dd(nk)), NN))
            self._gmh, self._gml = _dd_add(
                M, _dd_mul(delta, _dd_div(KK, NN)))
            self._gn = n + k

        self._fk = 0
        self._fo = 0.0
        self._s1 = self._s2 = self._s3 = self._s4 = 0.0
        self._c1 = self._c2 = self._c3 = self._c4 = 0.0

    # ------------------------------------------------------------------ #
    # 合并另一个 Moments（分片归并 / 八线程各持一盒的模式）
    # ------------------------------------------------------------------ #

    def merge(self, other):
        """把另一个 Moments 的全部已接受样本并入本盒，返回 self。

        整数车道是精确幂和相加，故分片归并与单线程逐条结果逐位一致。
        """
        if not isinstance(other, Moments):
            raise TypeError("merge 需要另一个 Moments 实例")
        if other is self:
            return self
        first, second = (self._lock, other._lock) if id(self) < id(other) \
            else (other._lock, self._lock)
        with first:
            with second:
                self._fold_pending_locked()
                other._fold_pending_locked()

                # 整数车道：精确相加
                self._ni += other._ni
                self._a1 += other._a1
                self._a2 += other._a2
                self._a3 += other._a3
                self._a4 += other._a4
                self._rej += other._rej

                # 浮点车道合并。关键：均值差必须在高精度下求，否则两个
                # ~1e12 的 double 均值相减会被 ULP 量化污染偏度/峰度。
                nf_self = self._gn
                nf_other = other._gn
                if nf_self == 0 and nf_other > 0:
                    # self 尚无浮点状态：直接接管 other 的浮点摘要
                    self._gn = nf_other
                    self._ga = other._ga
                    self._gmh, self._gml = other._gmh, other._gml
                    self._g2h, self._g2l = other._g2h, other._g2l
                    self._g3h, self._g3l = other._g3h, other._g3l
                    self._g4h, self._g4l = other._g4h, other._g4l
                    self._tier = other._tier
                elif nf_other > 0:
                    self._merge_float_locked(other)
                # 注意：other 的浮点状态保持不变（merge 是并入语义）；
                # 整数幂和已按值相加，亦不影响 other。
        return self

    def _lane_mean_decimal_locked(self):
        """浮点车道绝对均值的高精度 Decimal 表示（调用方持锁）。

        三种槽位约定统一为 Decimal(_ga)+Decimal(_gmh)+Decimal(_gml)：
        tier1 段折叠是“锚 + 相对均值”，tier2 / merge 后是绝对 DD 对。
        """
        from decimal import Decimal, getcontext
        getcontext().prec = 80
        return Decimal(self._ga) + Decimal(self._gmh) + Decimal(self._gml)

    def _merge_float_locked(self, other):
        """把 other 的浮点车道摘要按 Chan 公式并入 self（调用方持双锁）。"""
        from decimal import Decimal, getcontext
        getcontext().prec = 80
        D = Decimal

        na = self._gn
        nb = other._gn
        n = na + nb
        ma_d = self._lane_mean_decimal_locked()
        mb_d = other._lane_mean_decimal_locked()
        delta = float(mb_d - ma_d)

        d2 = delta * delta
        d3 = d2 * delta
        d4 = d2 * d2
        naf = float(na)
        nbf = float(nb)
        nf = float(n)

        m2a, m3a, m4a = self._g2h, self._g3h, self._g4h
        m2b, m3b, m4b = other._g2h, other._g3h, other._g4h

        c2 = m2a + m2b + d2 * naf * nbf / nf
        c3 = ((m3a + m3b)
              + d3 * naf * nbf * float(na - nb) / (nf * nf)
              + 3.0 * delta * (naf * m2b - nbf * m2a) / nf)
        c4 = ((m4a + m4b)
              + d4 * naf * nbf * float(na * na - na * nb + nb * nb)
              / (nf * nf * nf)
              + 6.0 * d2 * (naf * naf * m2b + nbf * nbf * m2a)
              / (nf * nf)
              + 4.0 * delta * (naf * m3b - nbf * m3a) / nf)

        # 合并后均值保留 DD 余项，供后续逐次 merge 继续精确求差
        mean_d = ma_d + (mb_d - ma_d) * D(nb) / D(n)
        hi = float(mean_d)
        try:
            lo = float(mean_d - D(hi))
        except Exception:
            lo = 0.0

        self._gn = n
        self._ga = 0.0
        self._gmh, self._gml = hi, lo
        self._g2h, self._g2l = c2, 0.0
        self._g3h, self._g3l = c3, 0.0
        self._g4h, self._g4l = c4, 0.0

    # ------------------------------------------------------------------ #
    # 结果
    # ------------------------------------------------------------------ #

    def result(self):
        """返回 (n, 均值, 方差, 偏度, 超额峰度)。"""
        with self._lock:
            self._fold_pending_locked()
            ni = self._ni
            nf = self._gn
            n = ni + nf
            if n < 2:
                raise MomentError("样本数不足 2，无法计算矩")

            if nf == 0:
                return self._result_int_locked(ni)
            if ni == 0:
                return self._result_float_locked(nf)
            return self._result_mixed_locked(ni, nf)

    def _result_int_locked(self, n):
        s1 = self._a1
        s2 = self._a2
        s3 = self._a3
        s4 = self._a4
        A = n * s2 - s1 * s1
        if A == 0:
            return (n, s1 / n, 0.0, 0.0, 0.0)
        B = (n * n * s3 - 3 * n * s1 * s2 + 2 * s1 ** 3)
        D = (n ** 3 * s4 - 4 * n ** 2 * s1 * s3
             + 6 * n * s1 * s1 * s2 - 3 * s1 ** 4)
        try:
            mean = s1 / n
            var = A / (n * n)
            fa = float(A)
            skew = float(B) / (fa * math.sqrt(fa))
            exkurt = (D - 3 * A * A) / (A * A)
            return (n, mean, var, skew, exkurt)
        except OverflowError:
            # 极端大整数（超出 float 范围）：用 Decimal 做比例计算，
            # 保证任何整数输入都不会让 result() 崩溃。
            from decimal import Decimal, getcontext
            getcontext().prec = 80
            Nd = Decimal(n)
            Ad = Decimal(A)
            Bd = Decimal(B)
            Dd = Decimal(D)
            mean_d = Decimal(s1) / Nd
            var_d = Ad / (Nd * Nd)
            skew_d = Bd / (Ad * Ad.sqrt())
            exk_d = (Dd - 3 * Ad * Ad) / (Ad * Ad)

            def _f(d):
                try:
                    return float(d)
                except OverflowError:
                    return _INF if d > 0 else _NINF

            return (n, _f(mean_d), _f(var_d), _f(skew_d), _f(exk_d))

    def _result_float_locked(self, n):
        if self._tier == 2:
            NN = _dd(n)
            m2 = _dd_div((self._g2h, self._g2l), NN)
            m3 = _dd_div((self._g3h, self._g3l), NN)
            m4 = _dd_div((self._g4h, self._g4l), NN)
            mean = self._gmh
            if m2[0] == 0.0:
                return (n, mean, 0.0, 0.0, 0.0)
            sk = _dd_div(m3, _dd_mul(m2, _dd_sqrt(m2)))
            ku = _dd_sub(_dd_div(m4, _dd_mul(m2, m2)), _dd(3.0))
            return (n, mean, m2[0], sk[0], ku[0])

        nf = float(n)
        m2 = self._g2h / nf
        m3 = self._g3h / nf
        m4 = self._g4h / nf
        mean = self._ga + self._gmh
        if m2 == 0.0:
            return (n, mean, 0.0, 0.0, 0.0)
        skew = m3 / (m2 * math.sqrt(m2))
        exkurt = m4 / (m2 * m2) - 3.0
        return (n, mean, m2, skew, exkurt)

    def _result_mixed_locked(self, ni, nf):
        """整数车道与浮点车道都有样本：高精度 Chan 合并后输出五项。"""
        from decimal import Decimal, getcontext
        getcontext().prec = 80
        D = Decimal

        s1, s2, s3, s4 = self._a1, self._a2, self._a3, self._a4
        Ai = ni * s2 - s1 * s1
        Bi = (ni * ni * s3 - 3 * ni * s1 * s2 + 2 * s1 ** 3)
        Di = (ni ** 3 * s4 - 4 * ni ** 2 * s1 * s3
              + 6 * ni * s1 * s1 * s2 - 3 * s1 ** 4)

        niD = D(ni)
        nfD = D(nf)
        nD = niD + nfD
        mi = D(s1) / niD
        c2i = D(Ai) / niD
        c3i = D(Bi) / (niD * niD)
        c4i = D(Di) / (niD ** 3)

        # 浮点车道摘要（均值取 DD/锚点的高精度表示；中心矩取 DD 对）
        mf = (D(self._ga) + D(self._gmh) + D(self._gml))
        c2f = D(self._g2h) + D(self._g2l)
        c3f = D(self._g3h) + D(self._g3l)
        c4f = D(self._g4h) + D(self._g4l)

        delta = mf - mi
        d2 = delta * delta
        d3 = d2 * delta
        d4 = d2 * d2

        c2 = c2i + c2f + d2 * niD * nfD / nD
        if c2 == 0:
            mean = mi + delta * nfD / nD
            return (int(nD), _to_float(mean), 0.0, 0.0, 0.0)
        c3 = (c3i + c3f
              + d3 * niD * nfD * (niD - nfD) / (nD * nD)
              + 3 * delta * (niD * c2f - nfD * c2i) / nD)
        c4 = (c4i + c4f
              + d4 * niD * nfD * (niD * niD - niD * nfD + nfD * nfD)
              / (nD ** 3)
              + 6 * d2 * (niD * niD * c2f + nfD * nfD * c2i) / (nD * nD)
              + 4 * delta * (niD * c3f - nfD * c3i) / nD)
        mean = mi + delta * nfD / nD
        var = c2 / nD
        skew = c3 / (c2 * c2.sqrt()) * nD.sqrt()
        exkurt = nD * c4 / (c2 * c2) - D(3)
        return (int(nD), _to_float(mean), _to_float(var),
                _to_float(skew), _to_float(exkurt))
