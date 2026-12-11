//! 位矩阵转置。
//!
//! 位矩阵按行存放：一行占 `row_words(cols)` 个 `u64`，元素 (r, c) 位于
//! 第 `r * row_words(cols) + c / 64` 个字的第 `c % 64` 位（低位在前）。
//! 转置结果同构：`cols` 行、每行 `row_words(rows)` 个字。
//! 源矩阵与结果矩阵里超出实际行列的填充位都必须为零。
//!
//! 实现要点：按 64×64 位瓦片处理，每个瓦片在栈上 512 字节的缓冲里用
//! 掩码交换法就地转置，不申请堆内存，单次调用额外常驻远低于 4 KB。
//! 越出实际行数的行按零装入（保证结果填充位为零），源最后一字的
//! 填充位在装入时被掩掉（不参与运算）。

/// 一行要占多少个 64 位字。
pub fn row_words(cols: usize) -> usize {
    cols / 64 + usize::from(cols % 64 != 0)
}

/// 把 64×64 位矩阵就地转置：a[i] 的第 j 位与 a[j] 的第 i 位互换。
/// 经典掩码交换法，6 轮，每轮交换 2^k 大小的子块。
#[inline(always)]
fn transpose64(a: &mut [u64; 64]) {
    let mut m: u64 = 0x0000_0000_FFFF_FFFF;
    let mut j: usize = 32;
    while j != 0 {
        let mut k: usize = 0;
        while k < 64 {
            let t = ((a[k] >> j) ^ a[k + j]) & m;
            a[k] ^= t << j;
            a[k + j] ^= t;
            k = ((k | j) + 1) & !j;
        }
        j >>= 1;
        m ^= m << j;
    }
}

/// 把 `rows x cols` 的位矩阵转置进 `dst`；尺寸不符时返回 `Err`。
pub fn transpose_bits(src: &[u64], rows: usize, cols: usize, dst: &mut [u64]) -> Result<(), ()> {
    if rows == 0 || cols == 0 {
        return Err(());
    }
    let rw = row_words(cols);
    let dw = row_words(rows);
    if src.len() != rows.checked_mul(rw).ok_or(())? {
        return Err(());
    }
    if dst.len() != cols.checked_mul(dw).ok_or(())? {
        return Err(());
    }

    // 源最后一列字里有效位的掩码；填充位一律不读进结果。
    let spare = cols % 64;
    let tail = if spare == 0 { u64::MAX } else { (1u64 << spare) - 1 };

    let mut tile = [0u64; 64];

    // rb 是源里的行块号，也是结果行内的字序号；cb 是源里的列字块号。
    for rb in 0..dw {
        let r0 = rb * 64;
        let block_rows = (rows - r0).min(64);
        for cb in 0..rw {
            let is_tail = cb == rw - 1 && spare != 0;
            if block_rows == 64 && !is_tail {
                // 完整瓦片快路径：直接按行取字。
                for (i, t) in tile.iter_mut().enumerate() {
                    *t = src[(r0 + i) * rw + cb];
                }
            } else {
                // 边缘瓦片：越界行补零，尾字掩掉填充位。
                for (i, t) in tile.iter_mut().enumerate() {
                    let r = r0 + i;
                    let mut w = if r < rows { src[r * rw + cb] } else { 0 };
                    if is_tail {
                        w &= tail;
                    }
                    *t = w;
                }
            }
            transpose64(&mut tile);
            let c0 = cb * 64;
            let block_cols = (cols - c0).min(64);
            // 结果的每个字恰好被一个瓦片写到，越界列（填充位）不落盘，
            // 而块内零装入保证写下的字尾部填充位为零。
            for (i, t) in tile.iter().enumerate().take(block_cols) {
                dst[(c0 + i) * dw + rb] = *t;
            }
        }
    }
    Ok(())
}
