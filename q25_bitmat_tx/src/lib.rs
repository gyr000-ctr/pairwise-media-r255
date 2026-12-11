//! 位矩阵转置。
//!
//! 位矩阵按行存放：一行占 `row_words(cols)` 个 `u64`，元素 (r, c) 位于
//! 第 `r * row_words(cols) + c / 64` 个字的第 `c % 64` 位（低位在前）。
//! 转置结果同构：`cols` 行、每行 `row_words(rows)` 个字。
//! 源矩阵与结果矩阵里超出实际行列的填充位都必须为零。

/// 一行要占多少个 64 位字。
pub fn row_words(cols: usize) -> usize {
    let _ = cols;
    todo!()
}

/// 把 `rows x cols` 的位矩阵转置进 `dst`；尺寸不符时返回 `Err`。
pub fn transpose_bits(src: &[u64], rows: usize, cols: usize, dst: &mut [u64]) -> Result<(), ()> {
    let _ = (src, rows, cols, dst);
    todo!()
}
