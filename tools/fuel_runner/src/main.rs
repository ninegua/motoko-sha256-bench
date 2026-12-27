use std::error::Error;
use std::io::{self, Write};
use wasmtime::*;

struct HostState {
    pending: Vec<u8>,
    current_case: Option<String>,
    start_fuel: Option<u64>,
    results: Vec<(String, u64)>,
}

fn main() -> Result<(), Box<dyn Error>> {
    let mut args = std::env::args_os();
    let _program = args.next();
    let wasm_path = args
        .next()
        .ok_or("usage: fuel_runner <module.wasm>")?;

    let mut config = Config::new();
    config.consume_fuel(true);
    let engine = Engine::new(&config)?;
    let module = Module::from_file(&engine, &wasm_path)?;

    let mut store = Store::new(
        &engine,
        HostState {
            pending: Vec::new(),
            current_case: None,
            start_fuel: None,
            results: Vec::new(),
        },
    );
    store.set_fuel(u64::MAX / 4)?;

    let mut linker = Linker::new(&engine);
    linker.func_wrap(
        "wasi_snapshot_preview1",
        "fd_write",
        |mut caller: Caller<'_, HostState>,
         fd: i32,
         iovs: i32,
         iovs_len: i32,
         nwritten: i32|
         -> i32 {
            let Some(memory) = caller
                .get_export("memory")
                .and_then(|e| e.into_memory())
            else {
                return 21; // WASI errno::EFAULT
            };

            let mut buf = Vec::new();
            {
                let data = memory.data(&caller);
                let mut offset = iovs as usize;
                for _ in 0..iovs_len {
                    if offset + 8 > data.len() {
                        return 8; // EFAULT-ish
                    }
                    let ptr = u32::from_le_bytes(data[offset..offset + 4].try_into().unwrap()) as usize;
                    let len = u32::from_le_bytes(data[offset + 4..offset + 8].try_into().unwrap()) as usize;
                    offset += 8;
                    if ptr.checked_add(len).map_or(true, |end| end > data.len()) {
                        return 8;
                    }
                    buf.extend_from_slice(&data[ptr..ptr + len]);
                }
            }

            {
                let data = memory.data_mut(&mut caller);
                let end = nwritten as usize + 4;
                if end > data.len() {
                    return 8;
                }
                let written = u32::try_from(buf.len()).unwrap_or(u32::MAX);
                data[nwritten as usize..end].copy_from_slice(&written.to_le_bytes());
            }

            if fd == 1 {
                let _ = io::stdout().write_all(&buf);
                let _ = io::stdout().flush();
            }

            let fuel_now = caller.get_fuel().unwrap_or(0);
            let state = caller.data_mut();
            state.pending.extend_from_slice(&buf);
            while let Some(pos) = state.pending.iter().position(|&b| b == b'\n') {
                let line_bytes: Vec<u8> = state.pending.drain(..=pos).collect();
                let line = String::from_utf8_lossy(&line_bytes[..line_bytes.len() - 1]);
                let line = line.trim_end_matches('\r');
                if let Some(name) = line.strip_prefix("START ") {
                    state.current_case = Some(name.to_string());
                    state.start_fuel = Some(fuel_now);
                } else if let Some(rest) = line.strip_prefix("END ") {
                    if let Some(name) = rest.split(' ').next() {
                        if state.current_case.as_deref() == Some(name) {
                            if let Some(start) = state.start_fuel.take() {
                                state.results.push((name.to_string(), start.saturating_sub(fuel_now)));
                            }
                            state.current_case = None;
                        }
                    }
                }
            }

            0
        },
    )?;

    let instance = linker.instantiate(&mut store, &module)?;
    let start = instance.get_typed_func::<(), ()>(&mut store, "_start")?;
    start.call(&mut store, ())?;

    let results = std::mem::take(&mut store.data_mut().results);
    for (name, fuel) in results {
        println!("FUEL {} {}", name, fuel);
    }
    Ok(())
}
