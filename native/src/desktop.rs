//! DXGI Desktop Duplication for the primary display. x64, no SDK or CRT.
//! All entry points run on the same capture thread. The caller owns the output
//! buffer and the opaque, pointer-aligned session, initially zeroed.
#![no_std]
use core::ptr::{null, null_mut};

type P = *mut core::ffi::c_void;
#[repr(C)]
struct Id(u32, u16, u16, [u8; 8]);
const FACTORY: Id = Id(
    0x770aae78,
    0xf26f,
    0x4dba,
    [0xa8, 0x29, 0x25, 0x3c, 0x83, 0xd1, 0xb3, 0x87],
);
const OUTPUT: Id = Id(
    0x00cddea8,
    0x939b,
    0x4b83,
    [0xa3, 0x40, 0xa6, 0x85, 0x22, 0x66, 0x66, 0xcc],
);
const TEXTURE: Id = Id(
    0x6f15aaf2,
    0xd208,
    0x4e89,
    [0x9a, 0xb4, 0x48, 0x95, 0x35, 0xd3, 0x4f, 0x9c],
);
#[panic_handler]
fn panic(_: &core::panic::PanicInfo) -> ! {
    unsafe { core::arch::asm!("ud2", options(noreturn)) }
}
#[link(name = "dxgi", kind = "raw-dylib")]
extern "system" {
    fn CreateDXGIFactory1(id: &Id, out: *mut P) -> i32;
}
#[link(name = "d3d11", kind = "raw-dylib")]
extern "system" {
    fn D3D11CreateDevice(
        adapter: P,
        kind: u32,
        software: P,
        flags: u32,
        levels: P,
        count: u32,
        sdk: u32,
        dev: *mut P,
        level: P,
        ctx: *mut P,
    ) -> i32;
}
#[link(name = "ntdll", kind = "raw-dylib")]
extern "system" {
    fn RtlMoveMemory(dst: *mut u8, src: *const u8, n: usize);
}

// The slots below include inherited IUnknown/IDXGIObject/DeviceChild methods.
macro_rules! method {
    ($obj:expr,$slot:literal,($($arg:ty),*) -> $ret:ty) => {{
        let vt = *($obj as *const *const P);
        core::mem::transmute::<P,unsafe extern "system" fn(P,$($arg),*) -> $ret>(*vt.add($slot))
    }}
}
#[repr(transparent)]
struct Com(P);
impl Drop for Com {
    fn drop(&mut self) {
        unsafe {
            if !self.0.is_null() {
                method!(self.0,2,()->u32)(self.0);
            }
        }
    }
}
impl Com {
    unsafe fn query(&self, id: &Id) -> Result<Self, i32> {
        let mut out = Com(null_mut());
        check(method!(self.0,0,(&Id,*mut P)->i32)(self.0, id, &mut out.0))?;
        Ok(out)
    }
}
fn check(hr: i32) -> Result<(), i32> {
    if hr < 0 {
        Err(hr)
    } else {
        Ok(())
    }
}

#[repr(C)]
pub struct Session {
    duplication: Com,
    staging: Com,
    context: Com,
    device: Com,
    width: u32,
    height: u32,
    held: bool,
    valid: bool,
    pending: bool,
}
#[repr(C)]
struct OutputDesc {
    name: [u16; 32],
    rect: [i32; 4],
    attached: i32,
    rotation: u32,
    monitor: P,
}
#[repr(C)]
struct Map {
    data: *const u8,
    pitch: u32,
    depth: u32,
}

unsafe fn start(s: &mut Session) -> Result<(), i32> {
    let mut factory = Com(null_mut());
    check(CreateDXGIFactory1(&FACTORY, &mut factory.0))?;
    for i in 0..32 {
        let mut adapter = Com(null_mut());
        if method!(factory.0,12,(u32,*mut P)->i32)(factory.0, i, &mut adapter.0) < 0 {
            break;
        }
        for j in 0..32 {
            let mut output = Com(null_mut());
            if method!(adapter.0,7,(u32,*mut P)->i32)(adapter.0, j, &mut output.0) < 0 {
                break;
            }
            let mut desc = core::mem::MaybeUninit::<OutputDesc>::uninit();
            check(method!(output.0,7,(*mut OutputDesc)->i32)(
                output.0,
                desc.as_mut_ptr(),
            ))?;
            let d = desc.assume_init();
            if d.attached == 0 || d.rect[0] != 0 || d.rect[1] != 0 {
                continue;
            }
            if d.rotation > 1 || d.rect[2] as u32 != s.width || d.rect[3] as u32 != s.height {
                return Err(-2);
            }
            let out = output.query(&OUTPUT)?;
            check(D3D11CreateDevice(
                adapter.0,
                0,
                null_mut(),
                0,
                null_mut(),
                0,
                7,
                &mut s.device.0,
                null_mut(),
                &mut s.context.0,
            ))?;
            check(method!(out.0,22,(P,*mut P)->i32)(
                out.0,
                s.device.0,
                &mut s.duplication.0,
            ))?;
            // D3D11_TEXTURE2D_DESC: B8G8R8A8_UNORM, USAGE_STAGING, CPU_ACCESS_READ.
            let spec = [s.width, s.height, 1, 1, 87, 1, 0, 3, 0, 0x20000, 0];
            check(method!(s.device.0,5,(*const u32,P,*mut P)->i32)(
                s.device.0,
                spec.as_ptr(),
                null_mut(),
                &mut s.staging.0,
            ))?;
            return Ok(());
        }
    }
    Err(-3)
}

#[no_mangle]
pub extern "C" fn mini_desktop_size() -> usize {
    core::mem::size_of::<Session>()
}

#[no_mangle]
pub unsafe extern "C" fn mini_desktop_open(s: &mut Session, w: u32, h: u32) -> i32 {
    if w == 0 || h == 0 || w > 16384 || h > 16384 {
        return -1;
    }
    s.width = w;
    s.height = h;
    start(s).err().unwrap_or(0)
}

unsafe fn release(s: &mut Session) -> i32 {
    if !s.held {
        return 0;
    }
    s.held = false;
    method!(s.duplication.0,14,()->i32)(s.duplication.0)
}

// A zero result confirms an unchanged frame. Access loss invalidates all pixels.
unsafe fn poll(s: &mut Session, region: Option<[u32; 6]>) -> Result<i32, i32> {
    let dup = s.duplication.0;
    let mut info = core::mem::MaybeUninit::<[u64; 6]>::uninit(); // DXGI_OUTDUPL_FRAME_INFO
    let mut surface = Com(null_mut());
    let hr =
        method!(dup,8,(u32,*mut u64,*mut P)->i32)(dup, 1, info.as_mut_ptr().cast(), &mut surface.0);
    if hr as u32 == 0x887a0027 {
        return Ok(0);
    } // DXGI_ERROR_WAIT_TIMEOUT
    check(hr)?;
    s.held = true;
    // LastPresentTime == 0 signifies a hardware pointer update only.
    if s.valid && info.as_ptr().cast::<u64>().read() == 0 {
        return Ok(0);
    }
    let texture = surface.query(&TEXTURE)?;
    let mut desc = core::mem::MaybeUninit::<[u32; 11]>::uninit();
    method!(texture.0,10,(*mut u32)->())(texture.0, desc.as_mut_ptr().cast());
    let desc = desc.assume_init();
    if desc[0] != s.width || desc[1] != s.height || desc[4] != 87 {
        return Err(-4);
    }
    let ctx = s.context.0;
    let stage = s.staging.0;
    if let Some(bounds) = region {
        // CopySubresourceRegion packs the requested D3D11_BOX at (0,0).
        method!(ctx,46,(P,u32,u32,u32,u32,P,u32,*const u32)->())(
            ctx,
            stage,
            0,
            0,
            0,
            0,
            texture.0,
            0,
            bounds.as_ptr(),
        );
    } else {
        method!(ctx,47,(P,P)->())(ctx, stage, texture.0);
    }
    s.valid = true;
    s.pending = true;
    Ok(1)
}

// Map only when the local preview or an action needs pixels. Until then the
// newest desktop stays on the GPU and supersedes previous copies.
unsafe fn read(s: &mut Session, dst: *mut u8, width: u32, height: u32) -> Result<i32, i32> {
    let ctx = s.context.0;
    let stage = s.staging.0;
    let mut m = Map {
        data: null(),
        pitch: 0,
        depth: 0,
    };
    check(method!(ctx,14,(P,u32,u32,u32,*mut Map)->i32)(
        ctx, stage, 0, 1, 0, &mut m,
    ))?;
    let row = width as usize * 4;
    let stride = m.pitch as usize;
    let ok = stride >= row && !m.data.is_null();
    if ok {
        if row == stride {
            RtlMoveMemory(dst, m.data, row * height as usize)
        } else {
            for y in 0..height as usize {
                RtlMoveMemory(dst.add(y * row), m.data.add(y * stride), row)
            }
        }
    }
    method!(ctx,15,(P,u32)->())(ctx, stage, 0);
    if !ok {
        return Err(-5);
    }
    s.pending = false;
    Ok(2)
}

// bit 0 = newly acquired desktop, bit 1 = caller's CPU buffer was written.
#[no_mangle]
pub unsafe extern "C" fn mini_desktop_step(
    s: &mut Session,
    dst: *mut u8,
    len: usize,
    readback: u32,
) -> i32 {
    if s.staging.0.is_null() || dst.is_null() || len != s.width as usize * s.height as usize * 4 {
        return -1;
    }
    // The poller sleeps between reads. Release before sleeping so that the
    // compositor can publish the next frame during that interval.
    let result = poll(s, None);
    let acquired = match check(release(s)).and(result) {
        Ok(flag) => flag,
        Err(hr) => return hr,
    };
    if readback != 0 && s.pending {
        return read(s, dst, s.width, s.height)
            .map(|flag| flag | acquired)
            .unwrap_or_else(|hr| hr);
    }
    acquired
}
// Dedicated session for the game worker. The caller may alternate between
// the float crop and whole game. Never return pixels from a previous region.
#[no_mangle]
pub unsafe extern "C" fn mini_desktop_region(
    s: &mut Session,
    dst: *mut u8,
    len: usize,
    left: u32,
    top: u32,
    right: u32,
    bottom: u32,
) -> i32 {
    if s.staging.0.is_null()
        || dst.is_null()
        || left >= right
        || top >= bottom
        || right > s.width
        || bottom > s.height
    {
        return -1;
    }
    let (width, height) = (right - left, bottom - top);
    if len < width as usize * height as usize * 4 {
        return -1;
    }
    let result = poll(s, Some([left, top, 0, right, bottom, 1]));
    match check(release(s)).and(result) {
        Ok(0) => 0,
        Ok(_) => read(s, dst, width, height)
            .map(|v| v | 1)
            .unwrap_or_else(|hr| hr),
        Err(hr) => hr,
    }
}

#[no_mangle]
pub unsafe extern "C" fn mini_desktop_close(s: *mut Session) {
    release(&mut *s);
    core::ptr::drop_in_place(s);
}
