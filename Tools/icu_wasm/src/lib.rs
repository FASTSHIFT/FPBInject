// MIT License
// Copyright (c) 2025 - 2026 _VIFEXTech

//! LVGL image to PNG in the browser, for the WebSerial workbench.
//!
//! The server converts with the `icu` command line tool
//! (`icu convert - -f lvgl-v9 -F png`); this is the same conversion from
//! `icu_lib`, compiled to WebAssembly. Built by `build.sh` into
//! `Tools/WebServer/static/js/lib/icu/`.

use icu_lib::endecoder::{common, lvgl};
use icu_lib::midata::MiData;
use icu_lib::EncoderParams;
use wasm_bindgen::prelude::*;

/// Smallest LVGL v9 file: the 12-byte image header.
const LVGL_HEADER_SIZE: usize = 12;
/// LVGL v9 header magic (first byte).
const LVGL_V9_MAGIC: u8 = 0x19;

/// Convert an LVGL v9 binary image to PNG bytes.
///
/// Throws a string for input that is not an LVGL v9 image.
#[wasm_bindgen]
pub fn lvgl_to_png(data: &[u8]) -> Result<Vec<u8>, JsValue> {
    if data.len() < LVGL_HEADER_SIZE {
        return Err(JsValue::from_str("Not an LVGL image: shorter than its header"));
    }
    if data[0] != LVGL_V9_MAGIC {
        return Err(JsValue::from_str("Not an LVGL v9 image (bad magic)"));
    }
    let image = MiData::decode_from(&lvgl::LVGL {}, data.to_vec());
    let png = image.encode_into(&common::PNG {}, EncoderParams::default());
    if png.is_empty() {
        return Err(JsValue::from_str("Conversion failed"));
    }
    Ok(png)
}

/// Version of icu_lib this module was built with.
#[wasm_bindgen]
pub fn icu_version() -> String {
    "0.11.1".to_string()
}
