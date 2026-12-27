#![no_std]

use core::panic::PanicInfo;
use sha2::{Digest, Sha256};

#[panic_handler]
fn panic(_info: &PanicInfo) -> ! {
    core::arch::wasm32::unreachable()
}

#[repr(C)]
struct Iovec {
    ptr: *const u8,
    len: usize,
}

#[link(wasm_import_module = "wasi_snapshot_preview1")]
extern "C" {
    fn fd_write(fd: i32, iovs: *const Iovec, iovs_len: usize, nwritten: *mut usize) -> i32;
}

fn write_stdout(bytes: &[u8]) {
    let iov = Iovec {
        ptr: bytes.as_ptr(),
        len: bytes.len(),
    };
    let mut nwritten = 0usize;
    unsafe {
        fd_write(1, &iov, 1, &mut nwritten);
    }
}

const MAX_SIZE: usize = 1024 * 1024;
static mut BUF: [u8; MAX_SIZE] = [0; MAX_SIZE];

unsafe fn fill_data(size: usize) {
    let p = core::ptr::addr_of_mut!(BUF) as *mut u8;
    let mut i = 0;
    while i < size {
        *p.add(i) = ((i * 31 + 7) % 256) as u8;
        i += 1;
    }
}

struct Line {
    buf: [u8; 192],
    len: usize,
}

impl Line {
    fn new() -> Self {
        Self {
            buf: [0; 192],
            len: 0,
        }
    }

    fn push(&mut self, bytes: &[u8]) {
        let end = self.len + bytes.len();
        self.buf[self.len..end].copy_from_slice(bytes);
        self.len = end;
    }

    fn push_u64(&mut self, mut n: u64) {
        let mut digits = [0u8; 20];
        let mut i = digits.len();
        loop {
            i -= 1;
            digits[i] = b'0' + (n % 10) as u8;
            n /= 10;
            if n == 0 {
                break;
            }
        }
        self.push(&digits[i..]);
    }

    fn push_blob_debug(&mut self, digest: &[u8]) {
        const HEX: &[u8; 16] = b"0123456789ABCDEF";
        self.push(b"\"");
        for &b in digest {
            self.push(&[b'\\', HEX[(b >> 4) as usize], HEX[(b & 0x0f) as usize]]);
        }
        self.push(b"\"");
    }

    fn finish(&self) {
        write_stdout(&self.buf[..self.len]);
    }
}

fn print_start(label: &str) {
    let mut line = Line::new();
    line.push(b"START ");
    line.push(label.as_bytes());
    line.push(b"\n");
    line.finish();
}

fn print_end(label: &str, acc: u64, digest: &[u8]) {
    let mut line = Line::new();
    line.push(b"END ");
    line.push(label.as_bytes());
    line.push(b" ");
    line.push_u64(acc);
    line.push(b" ");
    line.push_blob_debug(digest);
    line.push(b"\n");
    line.finish();
}

unsafe fn run_case(label: &str, size: usize, iters: u64) {
    fill_data(size);
    let data = core::slice::from_raw_parts(core::ptr::addr_of!(BUF) as *const u8, size);

    // Compute the expected digest before timing (used only for verification).
    let expected = Sha256::digest(data);

    print_start(label);

    let mut acc: u64 = 0;
    let mut i: u64 = 0;
    while i < iters {
        let h = Sha256::digest(data);
        acc = acc.wrapping_add(h[0] as u64);
        i += 1;
    }

    print_end(label, acc, &expected);
}

#[no_mangle]
pub extern "C" fn _start() {
    unsafe {
        // Each case hashes 64 MiB in total.
        run_case("64B", 64, 1_048_576);
        run_case("1KiB", 1024, 65_536);
        run_case("64KiB", 64 * 1024, 1_024);
        run_case("1MiB", 1024 * 1024, 64);
    }
}
