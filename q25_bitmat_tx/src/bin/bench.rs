//! 位矩阵转置的吞吐对照：本实现 vs 逐位搬运的朴素写法。

use std::time::Instant;

use q25_bitmat_tx::{row_words, transpose_bits};

fn naive(src: &[u64], rows: usize, cols: usize, dst: &mut [u64]) {
    let rw = row_words(cols);
    let dw = row_words(rows);
    for w in dst.iter_mut() {
        *w = 0;
    }
    for r in 0..rows {
        for c in 0..cols {
            let bit = (src[r * rw + c / 64] >> (c % 64)) & 1;
            dst[c * dw + r / 64] |= bit << (r % 64);
        }
    }
}

fn fill(rows: usize, cols: usize, seed: u64) -> Vec<u64> {
    let rw = row_words(cols);
    let mut st = seed;
    let mut out = Vec::with_capacity(rows * rw);
    for _ in 0..rows * rw {
        st = st
            .wrapping_mul(6364136223846793005)
            .wrapping_add(1442695040888963407);
        out.push(st);
    }
    out
}

fn main() {
    for &(rows, cols) in &[(64usize, 4096usize), (512, 4096), (300, 1000)] {
        let src = fill(rows, cols, 7);
        let mut fast = vec![0u64; cols * row_words(rows)];
        let mut slow = vec![0u64; cols * row_words(rows)];
        transpose_bits(&src, rows, cols, &mut fast).unwrap();
        naive(&src, rows, cols, &mut slow);
        assert!(fast == slow, "{}x{} 与朴素结果不一致", rows, cols);

        let mut best_fast = f64::MAX;
        let mut best_slow = f64::MAX;
        for _ in 0..5 {
            let t0 = Instant::now();
            transpose_bits(&src, rows, cols, &mut fast).unwrap();
            let dt = t0.elapsed().as_secs_f64();
            if dt < best_fast {
                best_fast = dt;
            }
            let t1 = Instant::now();
            naive(&src, rows, cols, &mut slow);
            let dt = t1.elapsed().as_secs_f64();
            if dt < best_slow {
                best_slow = dt;
            }
        }
        let cells = (rows * cols) as f64;
        println!("形状 {}x{} 元素 {}", rows, cols, rows * cols);
        println!("  本实现 {:.3} 毫秒  每元素 {:.3} 纳秒", best_fast * 1e3, best_fast / cells * 1e9);
        println!("  朴素   {:.3} 毫秒  每元素 {:.3} 纳秒", best_slow * 1e3, best_slow / cells * 1e9);
        println!("  加速 {:.1} 倍  额外内存 1 KiB", best_slow / best_fast);
    }
}
