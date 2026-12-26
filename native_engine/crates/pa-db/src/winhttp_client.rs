//! Lightweight Zero-Dependency Win32 `WinHttp` HTTP/HTTPS Client for Windows 10/11.
//!
//! Uses OS-native Schannel TLS 1.2/1.3 (`winhttp.dll`) so pure-Rust `PlayAssistant.exe` can perform
//! user-triggered polite reference syncs and optional BYOK/Ollama LLM calls without OpenSSL bloat.

use std::collections::HashMap;
use std::ffi::c_void;
use std::ptr::{null, null_mut};

type HInternet = *mut c_void;

const WINHTTP_ACCESS_TYPE_DEFAULT_PROXY: u32 = 0;
const WINHTTP_FLAG_SECURE: u32 = 0x0080_0000;
const WINHTTP_ADDREQ_FLAG_ADD: u32 = 0x2000_0000;
const WINHTTP_ADDREQ_FLAG_REPLACE: u32 = 0x8000_0000;
const WINHTTP_QUERY_STATUS_CODE: u32 = 19;
const WINHTTP_QUERY_RAW_HEADERS_CRLF: u32 = 22;
const WINHTTP_QUERY_FLAG_NUMBER: u32 = 0x2000_0000;

#[link(name = "winhttp")]
extern "system" {
    fn WinHttpOpen(
        psz_agent_w: *const u16,
        dw_access_type: u32,
        psz_proxy_w: *const u16,
        psz_proxy_bypass_w: *const u16,
        dw_flags: u32,
    ) -> HInternet;
    fn WinHttpSetTimeouts(
        h_internet: HInternet,
        n_resolve_timeout: i32,
        n_connect_timeout: i32,
        n_send_timeout: i32,
        n_receive_timeout: i32,
    ) -> i32;
    fn WinHttpConnect(
        h_session: HInternet,
        pswz_server_name: *const u16,
        n_server_port: u16,
        dw_reserved: u32,
    ) -> HInternet;
    fn WinHttpOpenRequest(
        h_connect: HInternet,
        pwsz_verb: *const u16,
        pwsz_object_name: *const u16,
        pwsz_version: *const u16,
        pwsz_referrer: *const u16,
        ppwsz_accept_types: *const *const u16,
        dw_flags: u32,
    ) -> HInternet;
    fn WinHttpAddRequestHeaders(
        h_request: HInternet,
        lpsz_headers: *const u16,
        dw_headers_length: u32,
        dw_modifiers: u32,
    ) -> i32;
    fn WinHttpSendRequest(
        h_request: HInternet,
        lpsz_headers: *const u16,
        dw_headers_length: u32,
        lp_optional: *const c_void,
        dw_optional_length: u32,
        dw_total_length: u32,
        dw_context: usize,
    ) -> i32;
    fn WinHttpReceiveResponse(h_request: HInternet, lp_reserved: *mut c_void) -> i32;
    fn WinHttpQueryHeaders(
        h_request: HInternet,
        dw_info_level: u32,
        pwsz_name: *const u16,
        lp_buffer: *mut c_void,
        lpdw_buffer_length: *mut u32,
        lpdw_index: *mut u32,
    ) -> i32;
    fn WinHttpQueryDataAvailable(h_request: HInternet, lpdw_number_of_bytes_available: *mut u32) -> i32;
    fn WinHttpReadData(
        h_request: HInternet,
        lp_buffer: *mut c_void,
        dw_number_of_bytes_to_read: u32,
        lpdw_number_of_bytes_read: *mut u32,
    ) -> i32;
    fn WinHttpCloseHandle(h_internet: HInternet) -> i32;
}

struct HandleGuard(HInternet);
impl Drop for HandleGuard {
    fn drop(&mut self) {
        if !self.0.is_null() {
            unsafe {
                let _ = WinHttpCloseHandle(self.0);
            }
        }
    }
}

#[derive(Clone, Debug)]
pub struct WinHttpResponse {
    pub status: u16,
    pub headers: HashMap<String, String>,
    pub body: String,
}

fn to_wide_z(s: &str) -> Vec<u16> {
    s.encode_utf16().chain(std::iter::once(0)).collect()
}

fn parse_url_parts(url: &str) -> Result<(bool, String, u16, String), String> {
    let trimmed = url.trim();
    let (secure, rest, def_port) = if let Some(r) = trimmed.strip_prefix("https://") {
        (true, r, 443u16)
    } else if let Some(r) = trimmed.strip_prefix("http://") {
        (false, r, 80u16)
    } else {
        return Err(format!("지원하지 않는 URL 프로토콜입니다: {trimmed}"));
    };
    let (host_port, path) = match rest.find('/') {
        Some(idx) => (&rest[..idx], &rest[idx..]),
        None => (rest, "/"),
    };
    let (host, port) = if let Some((h, p_str)) = host_port.rsplit_once(':') {
        if let Ok(p) = p_str.parse::<u16>() {
            (h.to_string(), p)
        } else {
            (host_port.to_string(), def_port)
        }
    } else {
        (host_port.to_string(), def_port)
    };
    if host.is_empty() {
        return Err("URL 호스트가 비어 있습니다.".into());
    }
    Ok((secure, host, port, path.to_string()))
}

pub fn winhttp_request(
    method: &str,
    url: &str,
    user_agent: &str,
    headers: &[(&str, &str)],
    body: Option<&[u8]>,
    timeout_ms: i32,
) -> Result<WinHttpResponse, String> {
    let (secure, host, port, path) = parse_url_parts(url)?;
    let ua_w = to_wide_z(user_agent);
    let host_w = to_wide_z(&host);
    let verb_w = to_wide_z(&method.to_uppercase());
    let path_w = to_wide_z(&path);

    unsafe {
        let h_sess = HandleGuard(WinHttpOpen(
            ua_w.as_ptr(),
            WINHTTP_ACCESS_TYPE_DEFAULT_PROXY,
            null(),
            null(),
            0,
        ));
        if h_sess.0.is_null() {
            return Err("WinHttpOpen 초기화에 실패했습니다.".into());
        }
        let t_ms = timeout_ms.max(1500);
        let _ = WinHttpSetTimeouts(h_sess.0, 6000, 8000, t_ms, t_ms);

        let h_conn = HandleGuard(WinHttpConnect(h_sess.0, host_w.as_ptr(), port, 0));
        if h_conn.0.is_null() {
            return Err(format!("호스트 연결 실패: {host}:{port}"));
        }

        let flags = if secure { WINHTTP_FLAG_SECURE } else { 0 };
        let h_req = HandleGuard(WinHttpOpenRequest(
            h_conn.0,
            verb_w.as_ptr(),
            path_w.as_ptr(),
            null(),
            null(),
            null(),
            flags,
        ));
        if h_req.0.is_null() {
            return Err("WinHttpOpenRequest 생성에 실패했습니다.".into());
        }

        for &(hk, hv) in headers {
            if hk.trim().is_empty() || hv.trim().is_empty() {
                continue;
            }
            let line = format!("{}: {}\r\n", hk.trim(), hv.trim());
            let line_w = to_wide_z(&line);
            let _ = WinHttpAddRequestHeaders(
                h_req.0,
                line_w.as_ptr(),
                u32::MAX,
                WINHTTP_ADDREQ_FLAG_ADD | WINHTTP_ADDREQ_FLAG_REPLACE,
            );
        }

        let (opt_ptr, opt_len) = match body {
            Some(b) if !b.is_empty() => (b.as_ptr() as *const c_void, b.len() as u32),
            _ => (null(), 0u32),
        };
        if WinHttpSendRequest(h_req.0, null(), 0, opt_ptr, opt_len, opt_len, 0) == 0 {
            return Err(format!("네트워크 요청 전송 실패 ({host})"));
        }
        if WinHttpReceiveResponse(h_req.0, null_mut()) == 0 {
            return Err(format!("네트워크 응답 수신 실패 ({host})"));
        }

        let mut status_code: u32 = 0;
        let mut sc_len: u32 = core::mem::size_of::<u32>() as u32;
        if WinHttpQueryHeaders(
            h_req.0,
            WINHTTP_QUERY_STATUS_CODE | WINHTTP_QUERY_FLAG_NUMBER,
            null(),
            &mut status_code as *mut u32 as *mut c_void,
            &mut sc_len,
            null_mut(),
        ) == 0
        {
            return Err("HTTP 상태 코드 조회 실패".into());
        }

        // Read raw response headers
        let mut hdr_bytes: u32 = 0;
        let _ = WinHttpQueryHeaders(
            h_req.0,
            WINHTTP_QUERY_RAW_HEADERS_CRLF,
            null(),
            null_mut(),
            &mut hdr_bytes,
            null_mut(),
        );
        let mut resp_headers = HashMap::new();
        if hdr_bytes >= 4 && hdr_bytes <= 128 * 1024 {
            let mut wbuf = vec![0u16; (hdr_bytes as usize / 2) + 2];
            let mut actual = hdr_bytes;
            if WinHttpQueryHeaders(
                h_req.0,
                WINHTTP_QUERY_RAW_HEADERS_CRLF,
                null(),
                wbuf.as_mut_ptr() as *mut c_void,
                &mut actual,
                null_mut(),
            ) != 0
            {
                let end = wbuf.iter().position(|&c| c == 0).unwrap_or(wbuf.len());
                let raw_hdr = String::from_utf16_lossy(&wbuf[..end]);
                for ln in raw_hdr.lines().skip(1) {
                    if let Some((k, v)) = ln.split_once(':') {
                        resp_headers.insert(k.trim().to_lowercase(), v.trim().to_string());
                    }
                }
            }
        }

        // Stream response body (capped at 16 MiB)
        let mut out_bytes: Vec<u8> = Vec::new();
        loop {
            let mut avail: u32 = 0;
            if WinHttpQueryDataAvailable(h_req.0, &mut avail) == 0 || avail == 0 {
                break;
            }
            let chunk_sz = (avail as usize).min(65536);
            let mut chunk = vec![0u8; chunk_sz];
            let mut read_n: u32 = 0;
            if WinHttpReadData(
                h_req.0,
                chunk.as_mut_ptr() as *mut c_void,
                chunk_sz as u32,
                &mut read_n,
            ) == 0
                || read_n == 0
            {
                break;
            }
            out_bytes.extend_from_slice(&chunk[..read_n as usize]);
            if out_bytes.len() > 16 * 1024 * 1024 {
                return Err("응답 본문이 16MB 상한을 초과했습니다.".into());
            }
        }

        Ok(WinHttpResponse {
            status: status_code as u16,
            headers: resp_headers,
            body: String::from_utf8_lossy(&out_bytes).into_owned(),
        })
    }
}

/// Binary WinHTTP GET helper (preserves exact bytes for `.webp`/`.png` floor map tiles, capped at 8 MiB).
pub fn winhttp_get_bytes(
    url: &str,
    user_agent: &str,
    timeout_ms: i32,
) -> Result<(u16, Vec<u8>), String> {
    let (secure, host, port, path) = parse_url_parts(url)?;
    let ua_w = to_wide_z(user_agent);
    let host_w = to_wide_z(&host);
    let verb_w = to_wide_z("GET");
    let path_w = to_wide_z(&path);

    unsafe {
        let h_sess = HandleGuard(WinHttpOpen(
            ua_w.as_ptr(),
            WINHTTP_ACCESS_TYPE_DEFAULT_PROXY,
            null(),
            null(),
            0,
        ));
        if h_sess.0.is_null() {
            return Err("WinHttpOpen 초기화에 실패했습니다.".into());
        }
        let t_ms = timeout_ms.max(1500);
        let _ = WinHttpSetTimeouts(h_sess.0, 5000, 6000, t_ms, t_ms);

        let h_conn = HandleGuard(WinHttpConnect(h_sess.0, host_w.as_ptr(), port, 0));
        if h_conn.0.is_null() {
            return Err(format!("호스트 연결 실패: {host}:{port}"));
        }

        let flags = if secure { WINHTTP_FLAG_SECURE } else { 0 };
        let h_req = HandleGuard(WinHttpOpenRequest(
            h_conn.0,
            verb_w.as_ptr(),
            path_w.as_ptr(),
            null(),
            null(),
            null(),
            flags,
        ));
        if h_req.0.is_null() {
            return Err("WinHttpOpenRequest 생성에 실패했습니다.".into());
        }

        if WinHttpSendRequest(h_req.0, null(), 0, null(), 0, 0, 0) == 0 {
            return Err(format!("네트워크 요청 전송 실패 ({host})"));
        }
        if WinHttpReceiveResponse(h_req.0, null_mut()) == 0 {
            return Err(format!("네트워크 응답 수신 실패 ({host})"));
        }

        let mut status_code: u32 = 0;
        let mut sc_len: u32 = core::mem::size_of::<u32>() as u32;
        if WinHttpQueryHeaders(
            h_req.0,
            WINHTTP_QUERY_STATUS_CODE | WINHTTP_QUERY_FLAG_NUMBER,
            null(),
            &mut status_code as *mut u32 as *mut c_void,
            &mut sc_len,
            null_mut(),
        ) == 0
        {
            return Err("HTTP 상태 코드 조회 실패".into());
        }

        let mut out_bytes: Vec<u8> = Vec::new();
        loop {
            let mut avail: u32 = 0;
            if WinHttpQueryDataAvailable(h_req.0, &mut avail) == 0 || avail == 0 {
                break;
            }
            let chunk_sz = (avail as usize).min(65536);
            let mut chunk = vec![0u8; chunk_sz];
            let mut read_n: u32 = 0;
            if WinHttpReadData(
                h_req.0,
                chunk.as_mut_ptr() as *mut c_void,
                chunk_sz as u32,
                &mut read_n,
            ) == 0
                || read_n == 0
            {
                break;
            }
            out_bytes.extend_from_slice(&chunk[..read_n as usize]);
            if out_bytes.len() > 8 * 1024 * 1024 {
                return Err("바이너리 응답이 8MB 상한을 초과했습니다.".into());
            }
        }

        Ok((status_code as u16, out_bytes))
    }
}
