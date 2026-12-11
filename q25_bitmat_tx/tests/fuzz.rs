//! 补充性质测试：任意形状对拍朴素实现、垃圾填充位、脏目标缓冲、
//! 错误后可继续调用、八线程并发与单线程逐条一致。

use q25_bitmat_tx::{row_words, transpose_bits};

struct Lcg(u64);

impl Lcg {
    fn next(&mut self) -> u64 {
        self.0 = self
            .0
            .wrapping_mul(6364136223846793005)
            .wrapping_add(1442695040888963407);
        self.0
    }
}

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

/// 生成带随机有效位的源，尾部填充位按要求置零或灌垃圾。
fn make_src(rows: usize, cols: usize, rng: &mut Lcg, dirty_tail: bool) -> Vec<u64> {
    let rw = row_words(cols);
    let mut v: Vec<u64> = (0..rows * rw).map(|_| rng.next()).collect();
    let spare = cols % 64;
    if spare != 0 && !dirty_tail {
        let mask = (1u64 << spare) - 1;
        for r in 0..rows {
            v[r * rw + rw - 1] &= mask;
        }
    }
    v
}

fn shapes() -> Vec<(usize, usize)> {
    let mut v = vec![
        (1, 1),
        (1, 64),
        (1, 65),
        (1, 4096),
        (64, 1),
        (65, 1),
        (4096, 1),
        (2, 2),
        (63, 63),
        (64, 64),
        (65, 65),
        (63, 65),
        (65, 63),
        (128, 128),
        (129, 127),
        (7, 4096),
        (512, 64),
        (100, 257),
        (130, 130),
        (37, 130),
        (5, 100),
        (300, 1000),
        (3, 5),
        (1000, 3),
        (1, 1000),
        (1000, 1),
    ];
    // 再加一批确定性伪随机形状，覆盖任意边界。
    let mut rng = Lcg(0xdeadbeef);
    for _ in 0..40 {
        let r = (rng.next() % 200) as usize + 1;
        let c = (rng.next() % 200) as usize + 1;
        v.push((r, c));
    }
    v
}

#[test]
fn matches_naive_for_arbitrary_shapes() {
    let mut rng = Lcg(42);
    for &(rows, cols) in &shapes() {
        for dirty in [false, true] {
            let src = make_src(rows, cols, &mut rng, dirty);
            let dw = row_words(rows);
            // 目标缓冲先灌满垃圾，验证每个字都被覆写、填充位为零。
            let mut got = vec![u64::MAX; cols * dw];
            let mut want = vec![0u64; cols * dw];
            transpose_bits(&src, rows, cols, &mut got).unwrap();
            // 朴素参照需要先清掉源尾部的垃圾填充位。
            let clean = make_src_clean(&src, rows, cols);
            naive(&clean, rows, cols, &mut want);
            assert_eq!(got, want, "{}x{} dirty={} 与朴素不一致", rows, cols, dirty);
        }
    }
}

fn make_src_clean(src: &[u64], rows: usize, cols: usize) -> Vec<u64> {
    let rw = row_words(cols);
    let mut v = src.to_vec();
    let spare = cols % 64;
    if spare != 0 {
        let mask = (1u64 << spare) - 1;
        for r in 0..rows {
            v[r * rw + rw - 1] &= mask;
        }
    }
    v
}

#[test]
fn involutive_for_arbitrary_shapes() {
    let mut rng = Lcg(7);
    for &(rows, cols) in &shapes() {
        let src = make_src(rows, cols, &mut rng, false);
        let mut mid = vec![0u64; cols * row_words(rows)];
        let mut back = vec![0u64; rows * row_words(cols)];
        transpose_bits(&src, rows, cols, &mut mid).unwrap();
        transpose_bits(&mid, cols, rows, &mut back).unwrap();
        assert_eq!(back, src, "{}x{} 两次转置未还原", rows, cols);
    }
}

#[test]
fn malformed_inputs_never_panic_and_host_survives() {
    let mut rng = Lcg(9);
    // 各种畸形：零行、零列、源短、源长、目标短、目标长、巨大尺寸溢出。
    let src = vec![0u64; 16];
    let mut dst = vec![0u64; 16];
    assert!(transpose_bits(&src, 0, 0, &mut dst).is_err());
    assert!(transpose_bits(&src, 0, 1, &mut dst).is_err());
    assert!(transpose_bits(&src, 1, 0, &mut dst).is_err());
    assert!(transpose_bits(&src[..1], 2, 64, &mut dst).is_err());
    assert!(transpose_bits(&src, 1, 64, &mut dst[..0]).is_err());
    assert!(transpose_bits(&src, usize::MAX / 32, usize::MAX / 32, &mut dst).is_err());
    // 源/目标比需要的长也算尺寸不符。
    assert!(transpose_bits(&src, 1, 64, &mut dst).is_err());
    // 宿主随后仍可正常调用。
    let s = make_src(37, 130, &mut rng, true);
    let mut d = vec![0u64; 130 * row_words(37)];
    assert!(transpose_bits(&s, 37, 130, &mut d).is_ok());
}

#[test]
fn eight_threads_match_single_threaded() {
    let jobs: Vec<(usize, usize, u64)> = (0..64)
        .map(|i| {
            let r = (i * 37 % 130) + 1;
            let c = (i * 53 % 260) + 1;
            (r, c, i as u64 + 1)
        })
        .collect();
    // 单线程参照。
    let want: Vec<Vec<u64>> = jobs
        .iter()
        .map(|&(r, c, seed)| {
            let mut rng = Lcg(seed);
            let src = make_src(r, c, &mut rng, true);
            let mut d = vec![0u64; c * row_words(r)];
            transpose_bits(&src, r, c, &mut d).unwrap();
            d
        })
        .collect();
    // 八线程分片处理同样的任务。
    let mut handles = Vec::new();
    for chunk in jobs.chunks(8).map(|c| c.to_vec()).collect::<Vec<_>>() {
        handles.push(std::thread::spawn(move || {
            chunk
                .iter()
                .map(|&(r, c, seed)| {
                    let mut rng = Lcg(seed);
                    let src = make_src(r, c, &mut rng, true);
                    let mut d = vec![0u64; c * row_words(r)];
                    transpose_bits(&src, r, c, &mut d).unwrap();
                    d
                })
                .collect::<Vec<_>>()
        }));
    }
    let got: Vec<Vec<u64>> = handles
        .into_iter()
        .flat_map(|h| h.join().unwrap())
        .collect();
    assert_eq!(got, want, "八线程结果与单线程不一致");
}
