//! Fishing float detection on a borrowed BGRA region. No allocations or retained pixels.
#![no_std]

#[panic_handler]
fn panic(_: &core::panic::PanicInfo) -> ! {
    unsafe { core::arch::asm!("ud2", options(noreturn)) }
}

struct Pixels<'a> {
    data: &'a [u8],
    w: usize,
    h: usize,
    stride: usize,
}

impl Pixels<'_> {
    #[inline(always)]
    fn pixel(&self, x: usize, y: usize) -> (i32, i32, i32) {
        // Only called inside the validated rectangle below.
        unsafe {
            let p = self.data.as_ptr().add(y * self.stride + 4 * x);
            (*p.add(2) as i32, *p.add(1) as i32, *p as i32)
        }
    }

    #[inline(always)]
    fn red(&self, x: usize, y: usize) -> bool {
        let (r, g, b) = self.pixel(x, y);
        r > 45 && r * 2 > 3 * g && r * 5 > 7 * b
    }

    fn candidate(&self, l: usize, r: usize, t: usize, b: usize) -> bool {
        let d = r - l;
        if !(3..=64).contains(&d)
            || 100 * d > 18 * self.w
            || b - t > d
            || l < d
            || self.w - r < d
            || t + b < 3 * d
            || self.h * 2 - (t + b) < 3 * d
        {
            return false;
        }
        let mut white = 0;
        for y in t - d..b + d {
            for x in l..r {
                let (rv, g, bv) = self.pixel(x, y);
                white += (g > 65 && (rv - g).abs() < 42 && (g - bv).abs() < 42) as usize;
            }
        }
        if white < 2 || white * 100 < 8 * d * d {
            return false;
        }
        let top = t.saturating_sub(2 * d);
        let bottom = (b + 2 * d).min(self.h);
        let mut blue = 0;
        for y in top..bottom {
            for x in l - d..r + d {
                let (rv, g, bv) = self.pixel(x, y);
                blue += (bv > rv + 12 && bv > g + 5 && bv > 32) as usize;
            }
        }
        blue * 100 > 42 * (bottom - top) * 3 * d
    }

    fn find(&self, out: &mut [i32; 3]) -> i32 {
        let mut found = 0;
        let mut top = 0;
        for y in 0..=self.h {
            if y < self.h {
                let mut n = 0;
                for x in 0..self.w {
                    n += self.red(x, y) as u32;
                    if n == 3 {
                        break;
                    }
                }
                if n >= 3 {
                    continue;
                }
            }
            if (1..=32).contains(&(y - top)) {
                let (mut left, mut right) = (0, 0);
                for x in 0..=self.w {
                    if x < self.w && (top..y).any(|j| self.red(x, j)) {
                        if right == 0 {
                            left = x;
                        }
                        right = x + 1;
                    } else if right > 0 && (x == self.w || x - right >= 3) {
                        if self.candidate(left, right, top, y) {
                            if found != 0 {
                                return 2;
                            }
                            *out = [
                                (left + right) as i32,
                                (top + y) as i32,
                                (right - left) as i32,
                            ];
                            found = 1;
                        }
                        right = 0;
                    }
                }
            }
            top = y + 1;
        }
        found
    }

    fn wet(&self, lock: &[i32; 4]) -> bool {
        let [cx, cy, width, threshold] = *lock;
        if !(6..=64).contains(&width)
            || cx < width
            || cy < 0
            || cx as usize + width as usize > self.w
            || cy as usize >= self.h
            || threshold < 0
        {
            return false;
        }
        let (d, x, y) = (width as usize, (cx - width) as usize, cy as usize);
        let rows = (self.h - y).min(4 * d);
        let (mut top, mut left, mut right, mut sum, mut count) = (0, 2 * d, 0, 0, 0);
        // Up to 128 columns. A bit marks any submerged red stripe pixel.
        let mut columns = [0u64; 2];
        for j in 0..=rows {
            let mut mask = [0u64; 2];
            let (mut n, mut green) = (0, 0);
            if j < rows {
                for i in 0..2 * d {
                    let (r, g, b) = self.pixel(x + i, y + j);
                    if r > g + 9 && b > r + 8 && b > 52 {
                        n += 1;
                        green += g;
                        mask[i / 64] |= 1u64 << (i % 64);
                    }
                }
            }
            if n >= 3 && 100 * n >= 35 * d {
                sum += green;
                count += n;
                columns[0] |= mask[0];
                columns[1] |= mask[1];
                continue;
            }
            if j > top && top >= threshold as usize && (j - top) * 100 <= 65 * d && j < rows {
                let (mut total, mut nr) = (0, 0);
                for i in 0..2 * d {
                    if columns[i / 64] & (1u64 << (i % 64)) != 0 {
                        left = left.min(i);
                        right = i;
                        total += i;
                        nr += 1;
                    }
                }
                let span = right + 1 - left;
                if span * 100 >= 55 * d
                    && span * 2 <= 3 * d
                    && total.abs_diff(d * nr) * 100 <= 35 * d * nr
                {
                    let mut rim = 0;
                    let end = (j + d / 3).min(rows);
                    for row in j..end {
                        for i in d / 2..d / 2 + d {
                            rim += self.pixel(x + i, y + row).1;
                        }
                    }
                    if rim * count as i32 > (sum + 15 * count as i32) * ((end - j) * d) as i32 {
                        let mut line = 0;
                        for row in 0..top {
                            for i in 0..2 * d {
                                let (r, g, b) = self.pixel(x + i, y + row);
                                line += (r.max(g).max(b) < 38) as usize;
                            }
                        }
                        if 5 * line < 2 * d {
                            return true;
                        }
                    }
                }
            }
            (top, left, right, sum, count) = (j + 1, 2 * d, 0, 0, 0);
            columns = [0, 0];
        }
        false
    }
}

/// Return 0 absent, 1 visible, 2 ambiguous, 3 submerged. Centers use half-pixels.
/// Safety: caller provides a readable region and valid aligned, non-overlapping arrays.
#[no_mangle]
pub unsafe extern "C" fn mini_float_scan(
    data: *const u8,
    len: usize,
    stride: usize,
    w: usize,
    h: usize,
    lock: *const [i32; 4],
    out: *mut [i32; 3],
) -> i32 {
    if data.is_null()
        || out.is_null()
        || w == 0
        || h == 0
        || w > 16384
        || h > 16384
        || stride < w * 4
        || stride > 4 * 65536
        || len < (h - 1) * stride + w * 4
        || len > isize::MAX as usize
    {
        return -1;
    }
    let image = Pixels {
        data: core::slice::from_raw_parts(data, len),
        stride,
        w,
        h,
    };
    let result = image.find(&mut *out);
    if result == 0 && !lock.is_null() && image.wet(&*lock) {
        3
    } else {
        result
    }
}
