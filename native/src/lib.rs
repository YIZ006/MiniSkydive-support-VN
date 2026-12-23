//! Windows x64, allocation-free. Buffers are owned by the Python caller.
//! No CRT or Windows SDK required. Tests exercise the exported ABI from Python.
#![no_std]

use core::{arch::x86_64::*, ptr};

// MSVC's floating-point marker is normally supplied by the CRT.
#[no_mangle]
pub static _fltused: i32 = 0x9875;

// No panicking operations on the FFI path. Fail fast on internal invariant faults.
#[panic_handler]
fn panic(_: &core::panic::PanicInfo) -> ! {
    unsafe { core::arch::asm!("ud2", options(noreturn)) }
}

#[no_mangle]
pub extern "C" fn mini_image_version() -> u32 {
    if __cpuid(1).ecx & (1 << 19) != 0 {
        2
    } else {
        0
    }
}

// Mirror Pillow's normalized bilinear filter and its 22-bit rounding per pass.
// At most eight source pixels contribute for reductions of up to 4:1.
#[repr(C)]
struct Kernel {
    start: usize,
    taps: usize,
    weights: [i32; 8],
}

unsafe fn prepare(table: *mut Kernel, src: usize, dst: usize) {
    let scale = src as f64 / dst as f64;
    for d in 0..dst {
        let center = (d as f64 + 0.5) * scale;
        let first = (center - scale + 0.5) as usize;
        let end = src.min((center + scale + 0.5) as usize);
        let k = table.add(d);
        (*k).start = first;
        (*k).taps = end - first;
        let weight = |i: usize| (1.0 - ((i as f64 + 0.5 - center) * (1.0 / scale)).abs()).max(0.0);
        let mut total = 0.0;
        for i in first..end {
            total += weight(i);
        }
        for i in first..end {
            *(*k).weights.as_mut_ptr().add(i - first) =
                (weight(i) / total * 4194304.0 + 0.5) as i32;
        }
    }
}

#[inline]
#[target_feature(enable = "sse4.1")]
unsafe fn sample(p: *const u8, stride: usize, k: &Kernel) -> __m128i {
    let mut sum = _mm_set1_epi32(1 << 21);
    let base = p.add(stride * k.start);
    for i in 0..k.taps {
        let px = ptr::read_unaligned(base.add(i * stride).cast::<i32>());
        let channels = _mm_cvtepu8_epi32(_mm_cvtsi32_si128(px));
        let w = _mm_set1_epi32(*k.weights.get_unchecked(i));
        sum = _mm_add_epi32(sum, _mm_mullo_epi32(channels, w));
    }
    _mm_srli_epi32::<22>(sum)
}

#[target_feature(enable = "sse4.1")]
unsafe fn resize(
    src: *const u8,
    tmp: *mut u8,
    dst: *mut u8,
    w: usize,
    h: usize,
    x: usize,
    y: usize,
    table: *mut Kernel,
    begin: usize,
    end: usize,
) {
    let vertical = table.add(x);
    prepare(vertical, h, y);
    let first = (*vertical.add(begin)).start;
    let last = &*vertical.add(end - 1);
    prepare(table, w, x);
    let pack = _mm_setr_epi8(0, 4, 8, 12, -1, -1, -1, -1, -1, -1, -1, -1, -1, -1, -1, -1);
    for row in first..last.start + last.taps {
        let line = src.add(row * w * 4);
        for col in 0..x {
            let value = sample(line, 4, &*table.add(col));
            let px = _mm_cvtsi128_si32(_mm_shuffle_epi8(value, pack));
            ptr::write_unaligned(tmp.add(((row - first) * x + col) * 4).cast(), px);
        }
    }
    let rgb = _mm_setr_epi8(8, 4, 0, 12, -1, -1, -1, -1, -1, -1, -1, -1, -1, -1, -1, -1);
    for row in begin..end {
        let k = &mut *vertical.add(row);
        k.start -= first;
        for col in 0..x {
            let value = sample(tmp.add(col * 4), x * 4, k);
            let px = _mm_cvtsi128_si32(_mm_shuffle_epi8(value, rgb));
            ptr::write_unaligned(dst.add(((row - begin) * x + col) * 4).cast(), px);
        }
    }
}

/// # Safety
/// Caller supplies three distinct live buffers of the given byte lengths.
/// Input is full BGRA. Output holds only rows [begin, end) as packed RGBX.
/// Scratch starts on an 8-byte boundary and is private to each worker.
#[no_mangle]
pub unsafe extern "C" fn mini_resize(
    src: *const u8,
    size: usize,
    w: usize,
    h: usize,
    dst: *mut u8,
    capacity: usize,
    x: usize,
    y: usize,
    scratch: *mut u8,
    space: usize,
    begin: usize,
    end: usize,
) -> i32 {
    if src.is_null()
        || dst.is_null()
        || scratch.is_null()
        || !(scratch as *mut Kernel).is_aligned()
        || w > 16384
        || h > 16384
        || x == 0
        || y == 0
        || x > w
        || y > h
        || w > x * 4
        || h > y * 4
        || size != w * h * 4
        || begin >= end
        || end > y
        || capacity < x * (end - begin) * 4
        || mini_image_version() != 2
    {
        return 0;
    }
    let offset = (x + y) * core::mem::size_of::<Kernel>();
    // Allow the filter radius above and below the requested stripe.
    let rows = ((end - begin) * h).div_ceil(y) + 8;
    if space < offset + x * rows * 4 {
        return 0;
    }
    resize(
        src,
        scratch.add(offset),
        dst,
        w,
        h,
        x,
        y,
        scratch.cast(),
        begin,
        end,
    );
    1
}
