//! 位矩阵转置的性质测试：与只读参照的摘要逐位比对。

use q25_bitmat_tx::{row_words, transpose_bits};

use std::alloc::{GlobalAlloc, Layout, System};
use std::cell::Cell;

thread_local! {
    static ALLOC_COUNT: Cell<u64> = const { Cell::new(0) };
    static TRACKING: Cell<bool> = const { Cell::new(false) };
}

struct Counting;

fn note_alloc() {
    if TRACKING.try_with(|c| c.get()).unwrap_or(false) {
        let _ = ALLOC_COUNT.try_with(|c| c.set(c.get() + 1));
    }
}

unsafe impl GlobalAlloc for Counting {
    unsafe fn alloc(&self, layout: Layout) -> *mut u8 {
        note_alloc();
        System.alloc(layout)
    }

    unsafe fn dealloc(&self, ptr: *mut u8, layout: Layout) {
        System.dealloc(ptr, layout)
    }

    unsafe fn realloc(&self, ptr: *mut u8, layout: Layout, new_size: usize) -> *mut u8 {
        note_alloc();
        System.realloc(ptr, layout, new_size)
    }
}

#[global_allocator]
static GLOBAL: Counting = Counting;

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
    let spare = cols % 64;
    if spare != 0 {
        let mask = (1u64 << spare) - 1;
        for r in 0..rows {
            out[r * rw + rw - 1] &= mask;
        }
    }
    out
}

fn digest(words: &[u64]) -> u64 {
    let mut h: u64 = 0xcbf29ce484222325;
    for w in words {
        for b in w.to_le_bytes() {
            h ^= b as u64;
            h = h.wrapping_mul(0x100000001b3);
        }
    }
    h
}

const CASES: [(usize, usize, u64, u64); 8] = [
    (1, 1, 1, 0xa8c7f832281a39c5),
    (3, 5, 2, 0xd97aa5f2cc9b4627),
    (64, 64, 3, 0x5b3ee1ddc5f7c39d),
    (100, 257, 4, 0xc24fc169e861e1ef),
    (130, 130, 5, 0x13b03d1e56c746d1),
    (7, 4096, 6, 0x7d4eb05f9a784055),
    (512, 64, 7, 0x8870aab61a25fe7c),
    (300, 1000, 8, 0xe9e5216ccd43ee51),
];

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

#[test]
fn digests_match_reference() {
    for &(rows, cols, seed, want) in CASES.iter() {
        let src = fill(rows, cols, seed);
        let mut dst = vec![0u64; cols * row_words(rows)];
        transpose_bits(&src, rows, cols, &mut dst).unwrap();
        assert_eq!(digest(&dst), want, "{}x{} 摘要不符", rows, cols);
    }
}

#[test]
fn transpose_is_involutive() {
    for &(rows, cols, seed) in [(3usize, 5usize, 2u64), (7, 4096, 6), (64, 64, 3), (130, 130, 5)]
        .iter()
    {
        let src = fill(rows, cols, seed);
        let mut mid = vec![0u64; cols * row_words(rows)];
        transpose_bits(&src, rows, cols, &mut mid).unwrap();
        let mut back = vec![0u64; rows * row_words(cols)];
        transpose_bits(&mid, cols, rows, &mut back).unwrap();
        assert_eq!(back, src, "{}x{} 不是对合", rows, cols);
    }
}

#[test]
fn result_padding_bits_are_zero() {
    let (rows, cols) = (37usize, 130usize);
    let src = fill(rows, cols, 11);
    let mut dst = vec![0u64; cols * row_words(rows)];
    transpose_bits(&src, rows, cols, &mut dst).unwrap();
    let dw = row_words(rows);
    let spare = rows % 64;
    if spare != 0 {
        for c in 0..cols {
            assert_eq!(dst[c * dw + dw - 1] >> spare, 0, "第 {} 行有多余位", c);
        }
    }
}

#[test]
fn source_padding_bits_are_ignored() {
    let (rows, cols) = (5usize, 100usize);
    let rw = row_words(cols);
    let src = fill(rows, cols, 12);
    let spare = cols % 64;
    let mask = if spare == 0 { u64::MAX } else { (1u64 << spare) - 1 };
    let mut noisy = src.clone();
    for r in 0..rows {
        noisy[r * rw + rw - 1] |= !mask;
    }
    let mut a = vec![0u64; cols * row_words(rows)];
    let mut b = vec![0u64; cols * row_words(rows)];
    transpose_bits(&src, rows, cols, &mut a).unwrap();
    transpose_bits(&noisy, rows, cols, &mut b).unwrap();
    assert_eq!(a, b, "填充位参与了转置");
}

#[test]
fn transpose_does_not_allocate() {
    let (rows, cols) = (300usize, 1000usize);
    let src = fill(rows, cols, 8);
    let mut dst = vec![0u64; cols * row_words(rows)];
    ALLOC_COUNT.with(|c| c.set(0));
    TRACKING.with(|c| c.set(true));
    let res = transpose_bits(&src, rows, cols, &mut dst);
    TRACKING.with(|c| c.set(false));
    let allocs = ALLOC_COUNT.with(|c| c.get());
    res.unwrap();
    assert_eq!(allocs, 0, "转置过程中申请了堆内存");
}

#[test]
fn rejects_impossible_shapes() {
    let src = vec![0u64; 8];
    let mut dst = vec![0u64; 8];
    assert!(transpose_bits(&src, 0, 64, &mut dst).is_err());
    assert!(transpose_bits(&src, 8, 0, &mut dst).is_err());
    assert!(transpose_bits(&src, 9, 64, &mut dst).is_err());
    assert!(transpose_bits(&src, 8, 64, &mut dst).is_err());
}

#[test]
fn row_words_rounds_up() {
    assert_eq!(row_words(1), 1);
    assert_eq!(row_words(64), 1);
    assert_eq!(row_words(65), 2);
    assert_eq!(row_words(4096), 64);
}

#[test]
fn beats_naive_by_a_wide_margin() {
    let (rows, cols) = (64usize, 4096usize);
    let src = fill(rows, cols, 9);
    let mut fast = vec![0u64; cols * row_words(rows)];
    let mut slow = vec![0u64; cols * row_words(rows)];
    let mut best_fast = f64::MAX;
    let mut best_slow = f64::MAX;
    for _ in 0..5 {
        let t0 = std::time::Instant::now();
        transpose_bits(&src, rows, cols, &mut fast).unwrap();
        let dt = t0.elapsed().as_secs_f64();
        if dt < best_fast {
            best_fast = dt;
        }
        let t1 = std::time::Instant::now();
        naive(&src, rows, cols, &mut slow);
        let dt = t1.elapsed().as_secs_f64();
        if dt < best_slow {
            best_slow = dt;
        }
    }
    assert_eq!(fast, slow, "与逐位搬运的结果不一致");
    assert!(
        best_slow >= best_fast * 5.0,
        "加速只有 {:.1} 倍",
        best_slow / best_fast
    );
}
