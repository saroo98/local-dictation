use std::{
    ffi::OsString,
    io::{Read, Write},
    net::{IpAddr, Ipv4Addr, SocketAddr, TcpStream},
    path::PathBuf,
    sync::{
        atomic::{AtomicBool, AtomicU64, Ordering},
        Arc, Mutex,
    },
    thread,
    time::{Duration, Instant, SystemTime, UNIX_EPOCH},
};

#[cfg(debug_assertions)]
use std::path::Path;

use serde::{Deserialize, Serialize};
use tauri::{
    menu::MenuBuilder,
    tray::{MouseButton, MouseButtonState, TrayIconBuilder, TrayIconEvent},
    Emitter, Manager, WindowEvent,
};
use tauri_plugin_dialog::DialogExt;

#[cfg(windows)]
mod windows_native;

const CONTROL_PORT: u16 = 49_731;
const CONNECT_TIMEOUT: Duration = Duration::from_millis(250);
const CONTROL_TIMEOUT: Duration = Duration::from_secs(2);
const RESOURCE_LOAD_TIMEOUT: Duration = Duration::from_secs(120);
const CONTROL_PROTOCOL_VERSION: u32 = 4;
const MAX_REQUEST_BYTES: usize = 65_536;
const MAX_RESPONSE_BYTES: usize = 1_048_576;
const BACKEND_START_POLL: Duration = Duration::from_millis(250);
const BACKEND_STOP_ATTEMPTS: usize = 12;
const BACKEND_SLOW_START_SECONDS: u64 = 45;
const BACKEND_START_TIMEOUT: Duration = Duration::from_secs(120);
const BACKEND_KILL_TIMEOUT: Duration = Duration::from_secs(5);
const SIDECAR_BINARY_NAME: &str = "local-dictation-backend";
const MAIN_WINDOW_LABEL: &str = "main";
const BUBBLE_WINDOW_LABEL: &str = "bubble";
const QUICK_POPOVER_WINDOW_LABEL: &str = "quick-popover";
const WINDOW_SAFE_MARGIN: i32 = 16;
const POPOVER_TAIL_SAFE_MARGIN: i32 = 16;

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
struct WindowPoint {
    x: i32,
    y: i32,
}

impl WindowPoint {
    fn new(x: i32, y: i32) -> Self {
        Self { x, y }
    }

    fn window_center(self, size: WindowSize) -> Self {
        Self::new(
            self.x.saturating_add(size.width / 2),
            self.y.saturating_add(size.height / 2),
        )
    }
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
struct WindowSize {
    width: i32,
    height: i32,
}

impl WindowSize {
    fn new(width: i32, height: i32) -> Self {
        Self { width, height }
    }

    fn scaled(self, ratio: f64) -> Self {
        Self::new(
            (self.width as f64 * ratio).round() as i32,
            (self.height as f64 * ratio).round() as i32,
        )
    }
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
struct WorkArea {
    x: i32,
    y: i32,
    width: i32,
    height: i32,
}

impl WorkArea {
    fn new(x: i32, y: i32, width: i32, height: i32) -> Self {
        Self {
            x,
            y,
            width,
            height,
        }
    }

    fn right(self) -> i32 {
        self.x + self.width
    }

    fn bottom(self) -> i32 {
        self.y + self.height
    }
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
struct PopoverPlacement {
    position: WindowPoint,
    tail_x: i32,
    tail_on_top: bool,
    hide_tail: bool,
}

#[derive(Clone, Debug, Serialize)]
struct PopoverPlacementEvent {
    tail_x: f64,
    tail_on_top: bool,
    hide_tail: bool,
}

#[derive(Debug, PartialEq, Eq)]
enum BackendLaunchStrategy {
    Sidecar,
    PythonFallback,
    MissingRequiredSidecar,
}

#[derive(Debug)]
struct ManagedBackendChild {
    #[cfg(windows)]
    tree: windows_native::ManagedTree,
    #[cfg(not(windows))]
    process: Mutex<std::process::Child>,
}

impl ManagedBackendChild {
    fn running(&self) -> Result<bool, String> {
        #[cfg(windows)]
        {
            self.tree.active_processes().map(|count| count > 0)
        }
        #[cfg(not(windows))]
        {
            self.process
                .lock()
                .map_err(|error| error.to_string())?
                .try_wait()
                .map(|exit| exit.is_none())
                .map_err(|error| error.to_string())
        }
    }

    fn exit_description(&self) -> String {
        #[cfg(windows)]
        {
            self.tree.exit_description().unwrap_or_else(|error| error)
        }
        #[cfg(not(windows))]
        {
            "process exited".to_string()
        }
    }

    fn terminate(&self) -> Result<(), String> {
        #[cfg(windows)]
        {
            self.tree.terminate()
        }
        #[cfg(not(windows))]
        {
            self.process
                .lock()
                .map_err(|error| error.to_string())?
                .kill()
                .map_err(|error| error.to_string())
        }
    }
}

#[cfg(not(windows))]
impl Drop for ManagedBackendChild {
    fn drop(&mut self) {
        let _ = self.terminate();
    }
}

#[derive(Debug, Deserialize)]
struct BridgeResponse<T> {
    ok: bool,
    data: Option<T>,
    error: Option<String>,
}

#[derive(Clone, Debug, Deserialize, Serialize)]
struct BackendHealth {
    version: String,
    pid: u32,
    status: String,
    protocol_version: u32,
    backend_owner: String,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    launch_id: Option<String>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    loading: Option<bool>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    recording_ready: Option<bool>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    error: Option<String>,
    model: String,
    language: String,
    device: String,
    uptime_seconds: f64,
}

#[derive(Clone, Debug, Serialize)]
struct BackendStatus {
    status: String,
    owned: bool,
    message: String,
    log_path: String,
    health: Option<BackendHealth>,
    launch_kind: Option<String>,
    starting_seconds: Option<f64>,
    last_error: Option<String>,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
enum LifecycleOperation {
    Start,
    Recover,
    Stop,
    Restart,
    Quit,
}

#[derive(Clone, Debug, Default)]
struct BackendManager {
    child: Option<Arc<ManagedBackendChild>>,
    launch_id: Option<String>,
    last_error: Option<String>,
    launch_kind: Option<String>,
    started_at: Option<Instant>,
    reached_health: bool,
    operation: Option<LifecycleOperation>,
    quitting: bool,
    retries: usize,
    retry_at: Option<Instant>,
    supervisor: Option<thread::Thread>,
}

impl BackendManager {
    fn schedule_recovery(&mut self) {
        if self.quitting || self.owned() || self.retry_at.is_some() {
            return;
        }
        if let Some(delay) = [500, 2_000, 8_000].get(self.retries) {
            self.retry_at = Some(Instant::now() + Duration::from_millis(*delay));
        }
    }

    fn owned(&self) -> bool {
        self.child.is_some()
    }

    fn matches_health(&self, health: &BackendHealth) -> bool {
        self.owned()
            && launch_identity_matches(self.launch_id.as_deref(), health.launch_id.as_deref())
    }

    fn clear_launch(&mut self) {
        self.child = None;
        self.launch_id = None;
        self.launch_kind = None;
        self.started_at = None;
        self.reached_health = false;
    }
}

fn launch_identity_matches(expected: Option<&str>, observed: Option<&str>) -> bool {
    expected.is_some_and(|expected| !expected.is_empty() && Some(expected) == observed)
}

#[derive(Debug)]
struct BridgeError {
    message: String,
    unavailable: bool,
}

impl BridgeError {
    fn failure(message: impl Into<String>) -> Self {
        Self {
            message: message.into(),
            unavailable: false,
        }
    }
}

#[tauri::command]
async fn bridge_call(request: String) -> Result<String, String> {
    tauri::async_runtime::spawn_blocking(move || bridge_call_blocking(request))
        .await
        .map_err(|error| error.to_string())?
}

fn bridge_call_blocking(request: String) -> Result<String, String> {
    let timeout = request_timeout(&request)?;
    bridge_request_at(control_address(), &request, timeout).map_err(|error| error.message)
}

fn control_address() -> SocketAddr {
    SocketAddr::new(IpAddr::V4(Ipv4Addr::LOCALHOST), CONTROL_PORT)
}

fn request_timeout(request: &str) -> Result<Duration, String> {
    if request.len() > MAX_REQUEST_BYTES || request.contains(['\r', '\n']) {
        return Err("Local bridge request exceeds its limit or contains a newline.".to_string());
    }
    let envelope: serde_json::Value = serde_json::from_str(request)
        .map_err(|error| format!("Local bridge request is invalid JSON: {error}"))?;
    match envelope.get("cmd").and_then(serde_json::Value::as_str) {
        Some(
            "set-settings" | "retry-resources" | "list-microphones" | "delete-model"
            | "pause-dictation" | "resume-dictation",
        ) => Ok(RESOURCE_LOAD_TIMEOUT),
        Some(_) => Ok(CONTROL_TIMEOUT),
        None => Err("Local bridge request requires a string command.".to_string()),
    }
}

fn bridge_request_at(
    address: SocketAddr,
    request: &str,
    timeout: Duration,
) -> Result<String, BridgeError> {
    bridge_request_with_limits(address, request, CONNECT_TIMEOUT, timeout)
}

fn bridge_request_with_limits(
    address: SocketAddr,
    request: &str,
    connect_timeout: Duration,
    timeout: Duration,
) -> Result<String, BridgeError> {
    if request.len() > MAX_REQUEST_BYTES {
        return Err(BridgeError::failure(
            "Local bridge request exceeds 65536 bytes.",
        ));
    }
    let deadline = Instant::now() + timeout;
    let stream =
        TcpStream::connect_timeout(&address, connect_timeout.min(timeout)).map_err(|error| {
            BridgeError {
                // Windows can time out before reporting refusal on a closed
                // loopback port. A timeout after connection stays unhealthy.
                unavailable: matches!(
                    error.kind(),
                    std::io::ErrorKind::ConnectionRefused | std::io::ErrorKind::TimedOut
                ),
                message: format!("Could not connect to local bridge: {error}"),
            }
        })?;
    bridge_exchange(stream, request, deadline)
}

fn bridge_exchange(
    mut stream: TcpStream,
    request: &str,
    deadline: Instant,
) -> Result<String, BridgeError> {
    let mut outgoing = request.as_bytes().to_vec();
    outgoing.push(b'\n');
    let mut written = 0;
    let write_deadline = deadline.min(Instant::now() + CONTROL_TIMEOUT);
    while written < outgoing.len() {
        let remaining = write_deadline.saturating_duration_since(Instant::now());
        if remaining.is_zero() {
            return Err(BridgeError::failure(
                "Local bridge write deadline exceeded.",
            ));
        }
        stream
            .set_write_timeout(Some(remaining))
            .map_err(|error| BridgeError::failure(error.to_string()))?;
        let count = stream
            .write(&outgoing[written..])
            .map_err(|error| BridgeError::failure(format!("Local bridge write failed: {error}")))?;
        if count == 0 {
            return Err(BridgeError::failure(
                "Local bridge closed during request write.",
            ));
        }
        written += count;
    }

    let mut response = Vec::new();
    let mut buffer = [0; 8192];
    loop {
        let remaining = deadline.saturating_duration_since(Instant::now());
        if remaining.is_zero() {
            return Err(BridgeError::failure(
                "Local bridge response deadline exceeded.",
            ));
        }
        stream
            .set_read_timeout(Some(remaining))
            .map_err(|error| BridgeError::failure(error.to_string()))?;
        let count = stream
            .read(&mut buffer)
            .map_err(|error| BridgeError::failure(format!("Local bridge read failed: {error}")))?;
        if count == 0 {
            return Err(BridgeError::failure(
                "Local bridge closed before a complete response.",
            ));
        }
        let end = buffer[..count].iter().position(|byte| *byte == b'\n');
        let used = end.unwrap_or(count);
        if response.len() + used > MAX_RESPONSE_BYTES {
            return Err(BridgeError::failure(
                "Local bridge response exceeds 1048576 bytes.",
            ));
        }
        response.extend_from_slice(&buffer[..used]);
        if end.is_some() {
            let text = String::from_utf8(response).map_err(|error| {
                BridgeError::failure(format!("Local bridge response is not UTF-8: {error}"))
            })?;
            let text = text.trim().to_string();
            if text.is_empty() {
                return Err(BridgeError::failure(
                    "Local bridge returned an empty response.",
                ));
            }
            return Ok(text);
        }
    }
}

fn health_from_bridge() -> Result<BackendHealth, BridgeError> {
    health_at(control_address(), CONNECT_TIMEOUT)
}

fn health_at(address: SocketAddr, connect_timeout: Duration) -> Result<BackendHealth, BridgeError> {
    let response = bridge_request_with_limits(
        address,
        r#"{"cmd":"health","args":{}}"#,
        connect_timeout,
        CONTROL_TIMEOUT,
    )?;
    parse_backend_health(&response)
}

#[cfg(windows)]
fn loopback_port_available(address: SocketAddr) -> bool {
    use windows_sys::Win32::Networking::WinSock::{
        bind, closesocket, setsockopt, WSACleanup, WSASocketW, WSAStartup, AF_INET, INVALID_SOCKET,
        SOCKADDR_IN, SOCK_STREAM, SOL_SOCKET, SO_EXCLUSIVEADDRUSE, WSA_FLAG_NO_HANDLE_INHERIT,
    };

    let SocketAddr::V4(address) = address else {
        return false;
    };
    if !address.ip().is_loopback() {
        return false;
    }
    let mut local = SOCKADDR_IN {
        sin_family: AF_INET,
        sin_port: address.port().to_be(),
        ..Default::default()
    };
    local.sin_addr.S_un.S_addr = u32::from_ne_bytes(address.ip().octets());
    // Never listen, reuse a binding or hold the socket while launching the backend.
    unsafe {
        if WSAStartup(0x0202, &mut Default::default()) != 0 {
            return false;
        }
        let probe = WSASocketW(
            AF_INET.into(),
            SOCK_STREAM,
            0,
            std::ptr::null(),
            0,
            WSA_FLAG_NO_HANDLE_INHERIT,
        );
        let mut available = false;
        if probe != INVALID_SOCKET {
            let exclusive = 1i32;
            available = setsockopt(
                probe,
                SOL_SOCKET,
                SO_EXCLUSIVEADDRUSE,
                (&exclusive as *const i32).cast(),
                size_of::<i32>() as i32,
            ) == 0
                && bind(
                    probe,
                    (&local as *const SOCKADDR_IN).cast(),
                    size_of::<SOCKADDR_IN>() as i32,
                ) == 0;
            closesocket(probe);
        }
        WSACleanup();
        available
    }
}

fn health_before_start(address: SocketAddr, owned: bool) -> Result<BackendHealth, BridgeError> {
    #[cfg(windows)]
    if !owned {
        // Retry a slow connection at the normal deadline unless an exclusive bind confirms vacancy.
        match health_at(address, Duration::from_millis(20)) {
            Err(error) if error.unavailable && !loopback_port_available(address) => {}
            result => return result,
        }
    }
    health_at(address, CONNECT_TIMEOUT)
}

fn parse_backend_health(response: &str) -> Result<BackendHealth, BridgeError> {
    let response: BridgeResponse<BackendHealth> =
        serde_json::from_str(response).map_err(|error| {
            BridgeError::failure(format!("Local bridge returned invalid JSON: {error}"))
        })?;
    if !response.ok {
        return Err(BridgeError::failure(
            response
                .error
                .unwrap_or_else(|| "Health request failed.".to_string()),
        ));
    }
    let health = response
        .data
        .ok_or_else(|| BridgeError::failure("Health response contains no data."))?;
    if health.protocol_version != CONTROL_PROTOCOL_VERSION {
        return Err(BridgeError::failure(format!(
            "Backend protocol {} is incompatible with this app (expected {}). Restart the matching backend.",
            health.protocol_version, CONTROL_PROTOCOL_VERSION
        )));
    }
    Ok(health)
}

fn backend_sidecar_args() -> [&'static str; 1] {
    ["--api"]
}

// Only the managed desktop session may request removal or microphone metering.
// Never expose the token to a webview or the public health response.
struct ModelToken(String);

type MicrophoneLevels = std::collections::BTreeMap<String, Option<f64>>;

fn parse_microphone_levels(response: &str) -> Result<MicrophoneLevels, String> {
    let reply: BridgeResponse<MicrophoneLevels> = serde_json::from_str(response)
        .map_err(|_| "Invalid microphone level response.".to_string())?;
    reply
        .data
        .filter(|_| reply.ok)
        .ok_or_else(|| "Microphone levels are unavailable.".to_string())
}

#[tauri::command]
async fn microphone_levels(
    window: tauri::WebviewWindow,
    all: bool,
) -> Result<MicrophoneLevels, String> {
    if window.label() != MAIN_WINDOW_LABEL {
        return Err("Check microphone levels from the main window.".into());
    }
    let app = window.app_handle().clone();
    tauri::async_runtime::spawn_blocking(move || {
        let manager = app.state::<Mutex<BackendManager>>();
        let snapshot = manager_snapshot(&manager)?;
        if !snapshot.owned() || snapshot.quitting || snapshot.operation.is_some() {
            return Err("Microphone levels require the app's own backend.".to_string());
        }
        // Connect before checking the launch so a listener replacing it after
        // the check cannot receive the token on a new connection.
        let deadline = Instant::now() + CONTROL_TIMEOUT;
        let stream = TcpStream::connect_timeout(&control_address(), CONNECT_TIMEOUT)
            .map_err(|_| "Microphone levels are unavailable.".to_string())?;
        let status = current_backend_status(&manager)?;
        if !status.owned
            || status.status != "ready"
            || !status
                .health
                .as_ref()
                .is_some_and(|health| snapshot.matches_health(health))
        {
            return Err("Microphone levels require the app's own backend.".to_string());
        }
        let token = app.state::<ModelToken>();
        let request =
            serde_json::json!({"cmd": "microphone-levels", "args": {"all": all, "token": token.0}});
        let response = bridge_exchange(stream, &request.to_string(), deadline)
            .map_err(|error| error.message)?;
        parse_microphone_levels(&response)
    })
    .await
    .map_err(|error| error.to_string())?
}

#[tauri::command]
async fn delete_model(window: tauri::WebviewWindow, choice: String) -> Result<(), String> {
    if window.label() != MAIN_WINDOW_LABEL {
        return Err("Remove models from the main window.".into());
    }
    let app = window.app_handle().clone();
    tauri::async_runtime::spawn_blocking(move || {
        let status = current_backend_status(&app.state::<Mutex<BackendManager>>())?;
        if !status.owned || status.status != "ready" {
            return Err("Only the app that started dictation can remove models.".to_string());
        }
        let token = app.state::<ModelToken>();
        let request = serde_json::json!({"cmd": "delete-model", "args": {"choice": choice, "token": token.0}});
        let response = bridge_call_blocking(request.to_string())?;
        let reply: BridgeResponse<serde_json::Value> = serde_json::from_str(&response)
            .map_err(|_| "Could not verify model removal.".to_string())?;
        if reply.ok && reply.data.is_some_and(|data| data["removed"] == true) {
            Ok(())
        } else {
            Err(reply.error.unwrap_or_else(|| "Could not remove this model.".into()))
        }
    }).await.map_err(|error| error.to_string())?
}

fn choose_backend_launch_strategy(
    debug_build: bool,
    sidecar_available: bool,
    python_available: bool,
) -> BackendLaunchStrategy {
    if sidecar_available {
        return BackendLaunchStrategy::Sidecar;
    }
    if debug_build && python_available {
        return BackendLaunchStrategy::PythonFallback;
    }
    BackendLaunchStrategy::MissingRequiredSidecar
}

#[cfg(debug_assertions)]
fn repo_root() -> PathBuf {
    let manifest_dir = PathBuf::from(env!("CARGO_MANIFEST_DIR"));
    if let Some(root) = manifest_dir
        .parent()
        .and_then(|desktop_dir| desktop_dir.parent())
    {
        root.to_path_buf()
    } else {
        manifest_dir
    }
}

fn runtime_data_root() -> PathBuf {
    std::env::var_os("LOCAL_DICTATION_DATA_DIR")
        .filter(|path| !path.is_empty())
        .map(PathBuf::from)
        .unwrap_or_else(|| PathBuf::from(r"C:\local-dictation"))
}

#[cfg(debug_assertions)]
fn sidecar_source_binary_path() -> PathBuf {
    repo_root()
        .join("desktop")
        .join("src-tauri")
        .join("binaries")
        .join(format!(
            "{SIDECAR_BINARY_NAME}-{}.exe",
            option_env!("TAURI_ENV_TARGET_TRIPLE").unwrap_or("x86_64-pc-windows-msvc")
        ))
}

fn log_path() -> String {
    runtime_data_root()
        .join("dictation_debug.log")
        .to_string_lossy()
        .to_string()
}

fn clamp_i32(value: i32, minimum: i32, maximum: i32) -> i32 {
    if maximum < minimum {
        return minimum;
    }
    value.clamp(minimum, maximum)
}

fn default_bubble_position(work_area: WorkArea, size: WindowSize, margin: i32) -> WindowPoint {
    WindowPoint::new(
        work_area.right() - size.width - margin,
        work_area.bottom() - size.height - margin,
    )
}

fn clamp_window_position(
    point: WindowPoint,
    work_area: WorkArea,
    size: WindowSize,
    margin: i32,
) -> WindowPoint {
    WindowPoint::new(
        clamp_i32(
            point.x,
            work_area.x + margin,
            work_area.right() - size.width - margin,
        ),
        clamp_i32(
            point.y,
            work_area.y + margin,
            work_area.bottom() - size.height - margin,
        ),
    )
}

fn saved_bubble_position_is_usable(point: WindowPoint) -> bool {
    // (0, 0) is the primary display’s top-left corner. Only reject the hidden Tk root.
    !(point.x <= -30_000 && point.y <= -30_000)
}

fn resolve_bubble_position(
    saved: Option<WindowPoint>,
    area: WorkArea,
    window_size: WindowSize,
) -> WindowPoint {
    match saved {
        Some(point) if saved_bubble_position_is_usable(point) => {
            clamp_window_position(point, area, window_size, 0)
        }
        _ => default_bubble_position(area, window_size, WINDOW_SAFE_MARGIN),
    }
}

fn place_popover_for_bubble(
    bubble_position: WindowPoint,
    bubble_size: WindowSize,
    popover_size: WindowSize,
    work_area: WorkArea,
    margin: i32,
    scale_factor: f64,
) -> PopoverPlacement {
    let center = bubble_position.window_center(bubble_size);
    let gap = (6.0 * scale_factor).round() as i32;
    let space_above = bubble_position.y - work_area.y - margin;
    let space_below = work_area.bottom() - margin - bubble_position.y - bubble_size.height;
    let space_left = bubble_position.x - work_area.x - margin;
    let space_right = work_area.right() - margin - bubble_position.x - bubble_size.width;
    // On a cramped display, preserve access to the bubble before the edge margin.
    let vertical_gap = space_above.max(space_below) - popover_size.height;
    let horizontal_gap = space_left.max(space_right) - popover_size.width;
    let beside = vertical_gap < gap && horizontal_gap > vertical_gap;
    let margin = if vertical_gap.max(horizontal_gap) < 0 {
        0
    } else {
        margin
    };
    let tail_on_top = space_above < popover_size.height + gap && space_below > space_above;
    let preferred = if beside {
        let x = if space_left > space_right {
            bubble_position.x - popover_size.width - gap
        } else {
            bubble_position.x + bubble_size.width + gap
        };
        WindowPoint::new(x, center.y - popover_size.height / 2)
    } else {
        let y = if tail_on_top {
            bubble_position.y + bubble_size.height + gap
        } else {
            bubble_position.y - popover_size.height - gap
        };
        WindowPoint::new(
            center.x - popover_size.width + (36.0 * scale_factor).round() as i32,
            y,
        )
    };
    let position = clamp_window_position(preferred, work_area, popover_size, margin);
    let tail_margin = (POPOVER_TAIL_SAFE_MARGIN as f64 * scale_factor).round() as i32;
    let tail_x = clamp_i32(
        center.x - position.x,
        tail_margin,
        popover_size.width - tail_margin,
    );

    PopoverPlacement {
        position,
        tail_x,
        tail_on_top,
        hide_tail: beside,
    }
}

fn work_area_from_monitor(monitor: &tauri::Monitor) -> WorkArea {
    let area = monitor.work_area();
    WorkArea::new(
        area.position.x,
        area.position.y,
        area.size.width as i32,
        area.size.height as i32,
    )
}

fn work_area_for_window(window: &tauri::WebviewWindow) -> WorkArea {
    window
        .current_monitor()
        .ok()
        .flatten()
        .or_else(|| window.primary_monitor().ok().flatten())
        .map(|monitor| work_area_from_monitor(&monitor))
        .unwrap_or_else(|| WorkArea::new(0, 0, 1920, 1080))
}

fn select_work_area(point: WindowPoint, areas: &[WorkArea], fallback: WorkArea) -> WorkArea {
    if let Some(area) = areas.iter().find(|area| {
        point.x >= area.x && point.x < area.right() && point.y >= area.y && point.y < area.bottom()
    }) {
        return *area;
    }
    areas
        .iter()
        .copied()
        .min_by_key(|area| {
            let x = point.x.clamp(area.x, area.right());
            let y = point.y.clamp(area.y, area.bottom());
            let dx = i128::from(point.x) - i128::from(x);
            let dy = i128::from(point.y) - i128::from(y);
            dx * dx + dy * dy
        })
        .unwrap_or(fallback)
}

fn screen_from_monitor(monitor: &tauri::Monitor) -> WorkArea {
    let position = monitor.position();
    let size = monitor.size();
    WorkArea::new(
        position.x,
        position.y,
        size.width as i32,
        size.height as i32,
    )
}

fn bounds_for_point(
    window: &tauri::WebviewWindow,
    point: WindowPoint,
    bounds: fn(&tauri::Monitor) -> WorkArea,
) -> WorkArea {
    if let Ok(Some(monitor)) = window.monitor_from_point(point.x.into(), point.y.into()) {
        return bounds(&monitor);
    }
    let areas = window
        .available_monitors()
        .unwrap_or_default()
        .iter()
        .map(bounds)
        .collect::<Vec<_>>();
    select_work_area(point, &areas, work_area_for_window(window))
}

fn bubble_bounds(window: &tauri::WebviewWindow, point: WindowPoint, size: WindowSize) -> WorkArea {
    bounds_for_point(window, point.window_center(size), screen_from_monitor)
}

fn physical_window_size(window: &tauri::WebviewWindow) -> Result<WindowSize, String> {
    let size = window.outer_size().map_err(|error| error.to_string())?;
    Ok(WindowSize::new(size.width as i32, size.height as i32))
}

fn set_window_visibility(window: &tauri::WebviewWindow, visible: bool) -> Result<(), String> {
    if visible {
        window.show()
    } else {
        window.hide()
    }
    .map_err(|error| error.to_string())?;
    window
        .emit_to(window.label(), "local-dictation:window-visibility", visible)
        .map_err(|error| error.to_string())
}

// A tray choice takes precedence over the main webview's delayed startup restore.
struct BubbleVisibilityChosen;

fn hide_windows(app: &tauri::AppHandle, labels: &[&str]) -> Result<(), String> {
    if labels.contains(&BUBBLE_WINDOW_LABEL) {
        app.manage(BubbleVisibilityChosen);
    }
    let mut result = Ok(());
    for label in labels {
        let hidden =
            webview_window(app, label).and_then(|window| set_window_visibility(&window, false));
        result = result.and(hidden);
    }
    result
}

fn show_main_window_with_route(
    app: &tauri::AppHandle,
    route: Option<String>,
) -> Result<(), String> {
    let main = webview_window(app, MAIN_WINDOW_LABEL)?;
    main.unminimize().map_err(|error| error.to_string())?;
    set_window_visibility(&main, true)?;
    let _ = main.set_focus();
    if let Some(route) = route {
        app.emit_to(MAIN_WINDOW_LABEL, "local-dictation:navigate", route)
            .map_err(|error| error.to_string())?;
    }
    Ok(())
}

fn prepare_quit(app: &tauri::AppHandle) -> Result<bool, String> {
    let manager = app.state::<Mutex<BackendManager>>();
    let mut state = manager
        .lock()
        .map_err(|_| "Backend manager lock poisoned.".to_string())?;
    if state.quitting {
        return Ok(false);
    }
    state.quitting = true;
    drop(state);
    let _ = hide_windows(
        app,
        &[
            BUBBLE_WINDOW_LABEL,
            QUICK_POPOVER_WINDOW_LABEL,
            MAIN_WINDOW_LABEL,
        ],
    );
    Ok(true)
}

fn quit_backend_blocking(app: tauri::AppHandle) -> Result<(), String> {
    let manager = app.state::<Mutex<BackendManager>>();
    let quit_failed = |error: &str| {
        if let Ok(mut state) = manager.lock() {
            state.last_error = Some(error.to_string());
            state.quitting = false;
            if let Some(worker) = &state.supervisor {
                worker.unpark();
            }
        }
        let _ = show_main_window_with_route(&app, Some("help".to_string()));
        app.dialog()
            .message(error)
            .title("Local Dictation could not quit")
            .show(|_| {});
    };
    let deadline = Instant::now() + Duration::from_secs(30);
    while !reserve_operation(&manager, LifecycleOperation::Quit)? {
        if Instant::now() >= deadline {
            let error =
                "The active backend operation did not finish before Quit's deadline.".to_string();
            quit_failed(&error);
            return Err(error);
        }
        thread::sleep(Duration::from_millis(50));
    }
    let guard = LifecycleGuard {
        app: app.clone(),
        operation: LifecycleOperation::Quit,
    };
    let result = stop_backend_blocking(&app).map(|_| ());
    drop(guard);
    if let Err(error) = &result {
        quit_failed(error);
    } else {
        app.exit(0);
    }
    result
}

fn quit_app_handle(app: &tauri::AppHandle) -> Result<(), String> {
    if prepare_quit(app)? {
        let app = app.clone();
        tauri::async_runtime::spawn_blocking(move || quit_backend_blocking(app));
    }
    Ok(())
}
fn setup_tray(app: &tauri::App) -> Result<(), String> {
    let menu = MenuBuilder::new(app)
        .text("show-app", "Show app")
        .text("show-bubble", "Show bubble")
        .text("hide-bubble", "Hide bubble")
        .separator()
        .text("quit", "Quit")
        .build()
        .map_err(|error| error.to_string())?;

    let mut tray = TrayIconBuilder::with_id("local-dictation")
        .tooltip("Local Dictation")
        .menu(&menu)
        .show_menu_on_left_click(false)
        .on_tray_icon_event(|tray, event| {
            if let TrayIconEvent::Click {
                button: MouseButton::Left,
                button_state: MouseButtonState::Up,
                ..
            } = event
            {
                let _ = show_main_window_with_route(tray.app_handle(), None);
            }
        })
        .on_menu_event(|app, event| match event.id().as_ref() {
            "show-app" => {
                let _ = show_main_window_with_route(app, None);
            }
            "show-bubble" => {
                let _ = bubble_restore(app.clone());
            }
            "hide-bubble" => {
                let _ = bubble_hide(app.clone());
            }
            "quit" => {
                let _ = quit_app_handle(app);
            }
            _ => {}
        });

    if let Some(icon) = app.default_window_icon().cloned() {
        tray = tray.icon(icon);
    }

    tray.build(app).map_err(|error| error.to_string())?;
    Ok(())
}

#[cfg(debug_assertions)]
fn python_candidates() -> Vec<PathBuf> {
    let root = repo_root();
    vec![
        root.join(r".venv\Scripts\pythonw.exe"),
        root.join(r".venv\Scripts\python.exe"),
    ]
}

#[cfg(debug_assertions)]
fn python_executable() -> Result<PathBuf, String> {
    python_candidates()
        .into_iter()
        .find(|path| path.exists())
        .ok_or_else(|| {
            format!(
                "Could not find Python in {}\\.venv\\Scripts.",
                repo_root().display()
            )
        })
}

#[cfg(debug_assertions)]
fn backend_script() -> Result<PathBuf, String> {
    let root_script = repo_root().join("backend").join("bubble_dictate.py");
    if root_script.exists() {
        return Ok(root_script);
    }

    Err(format!(
        "Backend source not found: {}",
        root_script.display()
    ))
}

#[cfg(debug_assertions)]
fn backend_workdir(script: &Path) -> PathBuf {
    script.parent().map(PathBuf::from).unwrap_or_else(repo_root)
}

fn manager_snapshot(manager: &Mutex<BackendManager>) -> Result<BackendManager, String> {
    manager
        .lock()
        .map(|state| state.clone())
        .map_err(|_| "Backend manager lock poisoned.".to_string())
}

fn reserve_operation(
    manager: &Mutex<BackendManager>,
    operation: LifecycleOperation,
) -> Result<bool, String> {
    let mut state = manager
        .lock()
        .map_err(|_| "Backend manager lock poisoned.".to_string())?;
    if state.quitting && operation != LifecycleOperation::Quit {
        return Err("Local Dictation is quitting.".to_string());
    }
    if state.operation.is_some() {
        return Ok(false);
    }
    if operation == LifecycleOperation::Recover {
        if state.owned() || !state.retry_at.is_some_and(|when| when <= Instant::now()) {
            return Ok(false);
        }
        state.retries += 1;
    } else {
        state.retries = 0;
    }
    state.retry_at = None;
    state.operation = Some(operation);
    Ok(true)
}

fn refresh_managed_launch(manager: &Mutex<BackendManager>) -> Result<BackendManager, String> {
    let snapshot = manager_snapshot(manager)?;
    if let Some(child) = snapshot.child.as_ref() {
        match child.running() {
            Ok(false) => {
                let description = child.exit_description();
                let mut state = manager
                    .lock()
                    .map_err(|_| "Backend manager lock poisoned.".to_string())?;
                if state.launch_id == snapshot.launch_id {
                    if state
                        .started_at
                        .is_some_and(|at| at.elapsed() >= Duration::from_secs(60))
                        && state.reached_health
                    {
                        state.retries = 0;
                    }
                    state.clear_launch();
                    state.last_error = match state.operation {
                        Some(
                            LifecycleOperation::Stop
                            | LifecycleOperation::Restart
                            | LifecycleOperation::Quit,
                        ) => None,
                        _ => Some(format!(
                            "Backend process exited {}: {description}",
                            if snapshot.reached_health {
                                "after becoming reachable"
                            } else {
                                "before becoming reachable"
                            }
                        )),
                    };
                    if state.last_error.is_some() {
                        state.schedule_recovery();
                    }
                }
            }
            Ok(true) => {}
            Err(error) => {
                let mut state = manager
                    .lock()
                    .map_err(|_| "Backend manager lock poisoned.".to_string())?;
                if state.launch_id == snapshot.launch_id {
                    state.last_error = Some(error);
                }
            }
        }
    }
    manager_snapshot(manager)
}

fn status_ready(health: BackendHealth, manager: &BackendManager) -> BackendStatus {
    let owned = manager.matches_health(&health);
    BackendStatus {
        status: "ready".to_string(),
        owned,
        message: if owned {
            "Local backend reachable."
        } else {
            "Existing local backend reachable."
        }
        .to_string(),
        log_path: log_path(),
        health: Some(health),
        launch_kind: if owned {
            manager.launch_kind.clone()
        } else {
            Some("existing".to_string())
        },
        starting_seconds: None,
        last_error: manager.last_error.clone(),
    }
}

fn status_not_running(message: impl Into<String>) -> BackendStatus {
    BackendStatus {
        status: "not_running".to_string(),
        owned: false,
        message: message.into(),
        log_path: log_path(),
        health: None,
        launch_kind: None,
        starting_seconds: None,
        last_error: None,
    }
}

fn status_starting(manager: &BackendManager) -> BackendStatus {
    let starting_seconds = manager
        .started_at
        .map(|started_at| started_at.elapsed().as_secs_f64());
    let operation = manager.operation;
    let stopping = matches!(
        operation,
        Some(LifecycleOperation::Stop | LifecycleOperation::Quit)
    );
    let timed_out = operation.is_none()
        && manager
            .started_at
            .is_some_and(|started_at| started_at.elapsed() >= BACKEND_START_TIMEOUT);
    let message = if stopping {
        "Stopping the owned backend."
    } else if manager.retry_at.is_some() || operation == Some(LifecycleOperation::Recover) {
        "Reconnecting to local dictation."
    } else if operation == Some(LifecycleOperation::Restart) {
        "Restarting the owned backend."
    } else if timed_out {
        "Backend did not become reachable within 120 seconds. Retry restarts the owned launch."
    } else if starting_seconds.unwrap_or_default() >= BACKEND_SLOW_START_SECONDS as f64 {
        "Backend is still starting. Open the log for initialization details."
    } else {
        "Backend starting. The control service is not reachable yet."
    };
    BackendStatus {
        status: if stopping {
            "stopping"
        } else if timed_out {
            "error"
        } else {
            "starting"
        }
        .to_string(),
        owned: manager.owned(),
        message: message.to_string(),
        log_path: log_path(),
        health: None,
        launch_kind: manager.launch_kind.clone(),
        starting_seconds,
        last_error: if timed_out {
            Some(message.to_string())
        } else {
            manager.last_error.clone()
        },
    }
}

fn status_error(message: impl Into<String>) -> BackendStatus {
    let message = message.into();
    BackendStatus {
        status: "error".to_string(),
        owned: false,
        message: message.clone(),
        log_path: log_path(),
        health: None,
        launch_kind: None,
        starting_seconds: None,
        last_error: Some(message),
    }
}

fn status_from_health_error(error: &BridgeError, manager: &BackendManager) -> BackendStatus {
    if error.unavailable && !manager.reached_health {
        if manager.owned() {
            return status_starting(manager);
        }
        return manager
            .last_error
            .as_ref()
            .map(status_error)
            .unwrap_or_else(|| status_not_running("Backend not running."));
    }
    BackendStatus {
        status: "unhealthy".to_string(),
        owned: manager.owned(),
        message: if error.unavailable {
            "The owned backend stopped responding. Restart it or open the log for details."
                .to_string()
        } else {
            format!(
                "A process on the local backend port is not compatible or did not respond: {}",
                error.message
            )
        },
        log_path: log_path(),
        health: None,
        launch_kind: manager
            .launch_kind
            .clone()
            .or_else(|| Some("existing".to_string())),
        starting_seconds: None,
        last_error: Some(error.message.clone()),
    }
}

fn record_health(
    manager: &Mutex<BackendManager>,
    health: &BackendHealth,
    observed_launch: Option<&str>,
) -> Result<BackendManager, String> {
    let mut state = manager
        .lock()
        .map_err(|_| "Backend manager lock poisoned.".to_string())?;
    // A reply from a job that just exited must not cancel its replacement.
    if observed_launch != state.launch_id.as_deref() {
        return Ok(state.clone());
    }
    state.retry_at = None;
    if state.matches_health(health) {
        state.reached_health = true;
        state.last_error = None;
    } else if state.owned() {
        state.last_error = Some(
            "A different backend is using the local port. It is not owned by this app session."
                .to_string(),
        );
    }
    Ok(state.clone())
}

fn current_backend_status(manager: &Mutex<BackendManager>) -> Result<BackendStatus, String> {
    let snapshot = refresh_managed_launch(manager)?;
    if snapshot.operation.is_some() || snapshot.retry_at.is_some() {
        return Ok(status_starting(&snapshot));
    }
    match health_from_bridge() {
        Ok(health) => {
            let snapshot = record_health(manager, &health, snapshot.launch_id.as_deref())?;
            Ok(status_ready(health, &snapshot))
        }
        Err(error) => Ok(status_from_health_error(&error, &snapshot)),
    }
}

fn sidecar_binary_path() -> Result<PathBuf, String> {
    #[cfg(debug_assertions)]
    {
        let source = sidecar_source_binary_path();
        if source.is_file() {
            return Ok(source);
        }
    }
    let executable = std::env::current_exe().map_err(|error| error.to_string())?;
    let directory = executable
        .parent()
        .ok_or_else(|| "Native executable has no directory.".to_string())?;
    let path = directory.join(format!(
        "{SIDECAR_BINARY_NAME}{}",
        std::env::consts::EXE_SUFFIX
    ));
    if path.is_file() {
        Ok(path)
    } else {
        Err(format!("Backend sidecar not found: {}", path.display()))
    }
}

fn next_launch_id() -> String {
    static COUNTER: AtomicU64 = AtomicU64::new(0);
    let timestamp = SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .unwrap_or_default()
        .as_nanos();
    format!(
        "{}-{timestamp:x}-{}",
        std::process::id(),
        COUNTER.fetch_add(1, Ordering::Relaxed)
    )
}

fn spawn_backend(
    app: &tauri::AppHandle,
    launch_id: &str,
) -> Result<(ManagedBackendChild, String), String> {
    let sidecar = sidecar_binary_path();
    #[cfg(debug_assertions)]
    let python = python_executable();
    #[cfg(debug_assertions)]
    let python_available = python.is_ok();
    #[cfg(not(debug_assertions))]
    let python_available = false;
    let (executable, args, workdir, launch_kind) = match choose_backend_launch_strategy(
        cfg!(debug_assertions),
        sidecar.is_ok(),
        python_available,
    ) {
        BackendLaunchStrategy::Sidecar => {
            let executable = sidecar?;
            let workdir = executable
                .parent()
                .map(PathBuf::from)
                .ok_or_else(|| "Backend sidecar has no directory.".to_string())?;
            (
                executable,
                backend_sidecar_args().map(OsString::from).to_vec(),
                workdir,
                "sidecar",
            )
        }
        BackendLaunchStrategy::PythonFallback => {
            #[cfg(debug_assertions)]
            {
                let script = backend_script()?;
                let workdir = backend_workdir(&script);
                (
                    python?,
                    vec![script.into_os_string(), OsString::from("--api")],
                    workdir,
                    "python-fallback",
                )
            }
            #[cfg(not(debug_assertions))]
            return Err("Python fallback is only available in debug builds.".to_string());
        }
        BackendLaunchStrategy::MissingRequiredSidecar => {
            return Err(
                "A required app file is missing. Reinstall Local Dictation to restore it."
                    .to_string(),
            )
        }
    };
    let owner_pid = std::process::id().to_string();
    let cuda_directory = app
        .path()
        .resource_dir()
        .map_err(|error| error.to_string())?
        .join("cuda")
        .to_string_lossy()
        .to_string();
    let token = app.state::<ModelToken>();
    let environment = [
        ("LOCAL_DICTATION_MODEL_TOKEN", token.0.as_str()),
        ("LOCAL_DICTATION_LAUNCH_ID", launch_id),
        ("LOCAL_DICTATION_OWNER_PID", owner_pid.as_str()),
        ("LOCAL_DICTATION_CUDA_DIR", cuda_directory.as_str()),
    ];
    #[cfg(windows)]
    let child = ManagedBackendChild {
        tree: windows_native::ManagedTree::spawn(&executable, &args, &workdir, &environment)?,
    };
    #[cfg(not(windows))]
    let child = {
        use std::process::{Command, Stdio};
        let mut command = Command::new(executable);
        command
            .args(args)
            .current_dir(workdir)
            .envs(environment)
            .stdin(Stdio::null())
            .stdout(Stdio::null())
            .stderr(Stdio::null());
        ManagedBackendChild {
            process: Mutex::new(
                command
                    .spawn()
                    .map_err(|error| format!("Failed to start backend: {error}"))?,
            ),
        }
    };
    Ok((child, launch_kind.to_string()))
}

fn wait_for_owned_exit(child: &ManagedBackendChild, timeout: Duration) -> Result<bool, String> {
    let deadline = Instant::now() + timeout;
    loop {
        if !child.running()? {
            return Ok(true);
        }
        if Instant::now() >= deadline {
            return Ok(false);
        }
        thread::sleep(BACKEND_START_POLL.min(deadline.saturating_duration_since(Instant::now())));
    }
}

fn stop_managed_launch(
    manager: &Mutex<BackendManager>,
    snapshot: &BackendManager,
    health: Option<&BackendHealth>,
) -> Result<(), String> {
    let Some(child) = snapshot.child.as_ref() else {
        return Ok(());
    };
    let matched = health.is_some_and(|health| snapshot.matches_health(health));
    if matched {
        let request = serde_json::json!({ "cmd": "shutdown-owned-backend", "args": { "launch_id": snapshot.launch_id } }).to_string();
        // Receiver validation is essential if another process has since taken the port.
        let _ = bridge_call_blocking(request);
    }
    // A launch that never became reachable received no shutdown request.
    // Preserve the grace period for a previously healthy backend that may still be busy.
    let grace = if matched || snapshot.reached_health {
        BACKEND_START_POLL * BACKEND_STOP_ATTEMPTS as u32
    } else {
        Duration::ZERO
    };
    if !wait_for_owned_exit(child, grace)? {
        child.terminate()?;
        if !wait_for_owned_exit(child, BACKEND_KILL_TIMEOUT)? {
            return Err(
                "Owned backend tree did not exit after termination. Restart was not started."
                    .to_string(),
            );
        }
    }
    let mut state = manager
        .lock()
        .map_err(|_| "Backend manager lock poisoned.".to_string())?;
    if state.launch_id == snapshot.launch_id {
        state.clear_launch();
        state.last_error = None;
    }
    Ok(())
}

fn start_backend_blocking(app: &tauri::AppHandle) -> Result<BackendStatus, String> {
    let manager = app.state::<Mutex<BackendManager>>();
    let snapshot = refresh_managed_launch(&manager)?;
    match health_before_start(control_address(), snapshot.owned()) {
        Ok(health) => {
            let snapshot = record_health(&manager, &health, snapshot.launch_id.as_deref())?;
            return Ok(status_ready(health, &snapshot));
        }
        // A previously healthy process may be busy. Only an explicit restart can replace it.
        Err(error) if !error.unavailable || snapshot.reached_health => {
            return Ok(status_from_health_error(&error, &snapshot));
        }
        Err(_) if snapshot.owned() => {
            if !snapshot
                .started_at
                .is_some_and(|at| at.elapsed() >= BACKEND_START_TIMEOUT)
            {
                return Ok(status_starting(&snapshot));
            }
            stop_managed_launch(&manager, &snapshot, None)?;
        }
        Err(_) => {}
    }
    if manager_snapshot(&manager)?.quitting {
        return Err("Local Dictation is quitting.".to_string());
    }
    let launch_id = next_launch_id();
    let (child, launch_kind) = spawn_backend(app, &launch_id)?;
    let mut state = manager
        .lock()
        .map_err(|_| "Backend manager lock poisoned.".to_string())?;
    state.child = Some(Arc::new(child));
    state.launch_id = Some(launch_id);
    state.launch_kind = Some(launch_kind);
    state.started_at = Some(Instant::now());
    state.retry_at = None;
    state.last_error = None;
    state.reached_health = false;
    Ok(status_starting(&state))
}

fn stop_backend_blocking(app: &tauri::AppHandle) -> Result<BackendStatus, String> {
    let manager = app.state::<Mutex<BackendManager>>();
    let snapshot = refresh_managed_launch(&manager)?;
    if snapshot.quitting && !snapshot.owned() {
        return Ok(status_not_running("No owned backend to stop."));
    }
    let health = health_from_bridge();
    stop_managed_launch(&manager, &snapshot, health.as_ref().ok())?;
    match health {
        Ok(health) if !snapshot.matches_health(&health) => {
            let mut status = status_ready(health, &BackendManager::default());
            status.message =
                "Existing backend was left running because this app did not launch it.".to_string();
            Ok(status)
        }
        Err(error) if !error.unavailable && !snapshot.owned() => {
            Ok(status_from_health_error(&error, &snapshot))
        }
        _ => Ok(status_not_running("Owned backend stopped.")),
    }
}

struct LifecycleGuard {
    app: tauri::AppHandle,
    operation: LifecycleOperation,
}

impl Drop for LifecycleGuard {
    fn drop(&mut self) {
        let manager = self.app.state::<Mutex<BackendManager>>();
        if let Ok(mut state) = manager.lock() {
            if state.operation == Some(self.operation) {
                state.operation = None;
                if let Some(worker) = &state.supervisor {
                    worker.unpark();
                }
            }
        };
    }
}

type LifecycleTask = tauri::async_runtime::JoinHandle<Result<BackendStatus, String>>;

// Keep recovery independent of WebView timers, including when all windows are hidden.
// Never replace a live job on the strength of a missed health check.
fn supervise_backend(app: tauri::AppHandle) {
    let manager = app.state::<Mutex<BackendManager>>();
    if let Ok(mut state) = manager.lock() {
        state.supervisor = Some(thread::current());
    }
    while wait_for_recovery(&manager).is_ok() {
        let _ = dispatch_lifecycle(&app, LifecycleOperation::Recover);
    }
}

fn wait_for_recovery(manager: &Mutex<BackendManager>) -> Result<(), String> {
    loop {
        let snapshot = refresh_managed_launch(manager)?;
        if snapshot.operation.is_some() || snapshot.quitting {
            thread::park();
        } else if let Some(when) = snapshot.retry_at {
            if when <= Instant::now() {
                return Ok(());
            }
            thread::park_timeout(when.saturating_duration_since(Instant::now()));
        } else if let Some(_child) = snapshot.child {
            #[cfg(windows)]
            _child.tree.wait_for_launcher_exit();
            thread::park_timeout(BACKEND_START_POLL);
        } else {
            thread::park();
        }
    }
}

fn dispatch_lifecycle(
    app: &tauri::AppHandle,
    operation: LifecycleOperation,
) -> Result<Option<LifecycleTask>, String> {
    let manager = app.state::<Mutex<BackendManager>>();
    if !reserve_operation(&manager, operation)? {
        return Ok(None);
    }
    let guard = LifecycleGuard {
        app: app.clone(),
        operation,
    };
    Ok(Some(tauri::async_runtime::spawn_blocking(move || {
        let app = &guard.app;
        let result = match operation {
            LifecycleOperation::Start | LifecycleOperation::Recover => start_backend_blocking(app),
            LifecycleOperation::Stop | LifecycleOperation::Quit => stop_backend_blocking(app),
            LifecycleOperation::Restart => {
                stop_backend_blocking(app).and_then(|_| start_backend_blocking(app))
            }
        };
        let manager = app.state::<Mutex<BackendManager>>();
        let mut result = result;
        if let Ok(mut state) = manager.lock() {
            if let Err(error) = &result {
                state.last_error = Some(error.clone());
            }
            if !matches!(
                operation,
                LifecycleOperation::Stop | LifecycleOperation::Quit
            ) && !state.owned()
                && !matches!(&result, Ok(status) if status.status == "ready")
            {
                state.schedule_recovery();
                if state.retry_at.is_some() {
                    result = Ok(status_starting(&state));
                }
            }
        }
        drop(manager);
        drop(guard);
        result
    })))
}

async fn run_lifecycle(
    app: tauri::AppHandle,
    operation: LifecycleOperation,
) -> Result<BackendStatus, String> {
    let Some(task) = dispatch_lifecycle(&app, operation)? else {
        return backend_status(app).await;
    };
    task.await
        .map_err(|error| format!("Backend lifecycle task failed: {error}"))?
}

#[tauri::command]
async fn backend_health() -> Result<BackendHealth, String> {
    tauri::async_runtime::spawn_blocking(|| health_from_bridge().map_err(|error| error.message))
        .await
        .map_err(|error| error.to_string())?
}

#[tauri::command]
async fn backend_status(app: tauri::AppHandle) -> Result<BackendStatus, String> {
    tauri::async_runtime::spawn_blocking(move || {
        current_backend_status(&app.state::<Mutex<BackendManager>>())
    })
    .await
    .map_err(|error| error.to_string())?
}

#[tauri::command]
async fn backend_start(app: tauri::AppHandle) -> Result<BackendStatus, String> {
    run_lifecycle(app, LifecycleOperation::Start).await
}

#[tauri::command]
async fn backend_stop(app: tauri::AppHandle) -> Result<BackendStatus, String> {
    run_lifecycle(app, LifecycleOperation::Stop).await
}

#[tauri::command]
async fn backend_restart(app: tauri::AppHandle) -> Result<BackendStatus, String> {
    run_lifecycle(app, LifecycleOperation::Restart).await
}
fn webview_window(app: &tauri::AppHandle, label: &str) -> Result<tauri::WebviewWindow, String> {
    app.get_webview_window(label)
        .ok_or_else(|| format!("Window not found: {label}"))
}

#[tauri::command]
fn bubble_show(
    window: tauri::WebviewWindow,
    x: Option<i32>,
    y: Option<i32>,
    always_on_top: bool,
) -> Result<(), String> {
    let app = window.app_handle().clone();
    // An early tray action controls visibility, but the saved stacking preference still applies.
    bubble_set_always_on_top(window, always_on_top)?;
    if app.try_state::<BubbleVisibilityChosen>().is_some() {
        return Ok(());
    }
    let saved = x.zip(y).map(|(x, y)| WindowPoint::new(x, y));
    show_bubble_window(&app, BubblePosition::Startup(saved))
}

enum BubblePosition {
    Startup(Option<WindowPoint>),
    Current,
}

impl BubblePosition {
    // Windows may assign an arbitrary initial position to the hidden webview.
    fn requested(self, current: Option<WindowPoint>) -> Option<WindowPoint> {
        match self {
            Self::Startup(saved) => saved,
            Self::Current => current,
        }
    }
}

fn show_bubble_window(app: &tauri::AppHandle, target: BubblePosition) -> Result<(), String> {
    let bubble = webview_window(app, BUBBLE_WINDOW_LABEL)?;
    let current = bubble
        .outer_position()
        .ok()
        .map(|position| WindowPoint::new(position.x, position.y));
    let saved = target.requested(current);
    let size = physical_window_size(&bubble)?;
    // First launch stays clear of the taskbar. Honor the entire display for user placement.
    let area = saved
        .filter(|point| saved_bubble_position_is_usable(*point))
        .map(|point| bubble_bounds(&bubble, point, size))
        .unwrap_or_else(|| work_area_for_window(&bubble));
    let position = resolve_bubble_position(saved, area, size);
    place_and_show_bubble(&bubble, position)
}

fn place_and_show_bubble(
    bubble: &tauri::WebviewWindow,
    position: WindowPoint,
) -> Result<(), String> {
    if bubble.outer_position().map(|p| (p.x, p.y)).ok() != Some((position.x, position.y)) {
        bubble
            .set_position(tauri::Position::Physical(tauri::PhysicalPosition::new(
                position.x, position.y,
            )))
            .map_err(|error| error.to_string())?;
    }
    set_window_visibility(bubble, true)?;
    #[cfg(windows)]
    windows_native::raise_bubble(bubble.hwnd().map_err(|error| error.to_string())?.0 as _)?;
    Ok(())
}

#[tauri::command]
fn bubble_set_always_on_top(window: tauri::WebviewWindow, enabled: bool) -> Result<(), String> {
    if window.label() != MAIN_WINDOW_LABEL {
        return Err("Change bubble preferences in Settings.".into());
    }
    webview_window(window.app_handle(), BUBBLE_WINDOW_LABEL)?
        .set_always_on_top(enabled)
        .map_err(|error| error.to_string())
}

fn bubble_at_percent(screen: WorkArea, size: WindowSize, x: u8, y: u8) -> WindowPoint {
    let offset =
        |available: i32, percent: u8| (available.max(0) * i32::from(percent.min(100)) + 50) / 100;
    WindowPoint::new(
        screen.x + offset(screen.width - size.width, x),
        screen.y + offset(screen.height - size.height, y),
    )
}

#[tauri::command]
fn bubble_place(window: tauri::WebviewWindow, x: Option<u8>, y: Option<u8>) -> Result<(), String> {
    if window.label() != MAIN_WINDOW_LABEL {
        return Err("Move the bubble from the main window.".into());
    }
    let monitor = window
        .current_monitor()
        .map_err(|e| e.to_string())?
        .ok_or("Could not find this display.")?;
    let size = WindowSize::new(44, 44).scaled(monitor.scale_factor());
    let point = match (x, y) {
        (Some(x), Some(y)) => bubble_at_percent(screen_from_monitor(&monitor), size, x, y),
        (None, None) => {
            default_bubble_position(work_area_from_monitor(&monitor), size, WINDOW_SAFE_MARGIN)
        }
        _ => return Err("Choose both coordinates.".into()),
    };
    let app = window.app_handle();
    app.manage(BubbleVisibilityChosen);
    let bubble = webview_window(app, BUBBLE_WINDOW_LABEL)?;
    place_and_show_bubble(&bubble, point)
}

#[tauri::command]
fn bubble_restore(app: tauri::AppHandle) -> Result<(), String> {
    app.manage(BubbleVisibilityChosen);
    show_bubble_window(&app, BubblePosition::Current)
}

#[tauri::command]
fn bubble_drag(window: tauri::WebviewWindow, x: f64, y: f64, raise: bool) -> Result<(), String> {
    if window.label() != BUBBLE_WINDOW_LABEL {
        return Err("Only the bubble can be dragged.".into());
    }
    // Keep pointer capture in the webview. The system title-bar move loop can
    // snap a window back into the work area when dropped above the taskbar.
    #[cfg(windows)]
    if raise {
        windows_native::raise_bubble(window.hwnd().map_err(|error| error.to_string())?.0 as _)?;
    }
    let scale = window.scale_factor().map_err(|error| error.to_string())?;
    let cursor = window
        .cursor_position()
        .map_err(|error| error.to_string())?;
    let size = physical_window_size(&window)?;
    let point = WindowPoint::new(
        (cursor.x - (x * scale).clamp(0., size.width as f64)).round() as i32,
        (cursor.y - (y * scale).clamp(0., size.height as f64)).round() as i32,
    );
    let position = clamp_window_position(point, bubble_bounds(&window, point, size), size, 0);
    window
        .set_position(tauri::PhysicalPosition::new(position.x, position.y))
        .map_err(|error| error.to_string())
}

#[tauri::command]
fn bubble_hide(app: tauri::AppHandle) -> Result<(), String> {
    hide_windows(&app, &[QUICK_POPOVER_WINDOW_LABEL, BUBBLE_WINDOW_LABEL])
}

fn position_quick_popover(app: &tauri::AppHandle) -> Result<(), String> {
    let bubble = webview_window(app, BUBBLE_WINDOW_LABEL)?;
    let popover = webview_window(app, QUICK_POPOVER_WINDOW_LABEL)?;
    let position = bubble.outer_position().map_err(|error| error.to_string())?;
    let position = WindowPoint::new(position.x, position.y);
    // A hidden popover may still have the DPI of the previous display.
    let scale = bubble.scale_factor().map_err(|error| error.to_string())?;
    let popover_scale = popover.scale_factor().map_err(|error| error.to_string())?;
    let size = physical_window_size(&bubble)?;
    let placement = place_popover_for_bubble(
        position,
        size,
        physical_window_size(&popover)?.scaled(scale / popover_scale),
        bounds_for_point(
            &bubble,
            position.window_center(size),
            work_area_from_monitor,
        ),
        WINDOW_SAFE_MARGIN,
        scale,
    );
    let current = popover
        .outer_position()
        .map_err(|error| error.to_string())?;
    if current.x != placement.position.x || current.y != placement.position.y {
        popover
            .set_position(tauri::Position::Physical(tauri::PhysicalPosition::new(
                placement.position.x,
                placement.position.y,
            )))
            .map_err(|error| error.to_string())?;
    }
    app.emit_to(
        QUICK_POPOVER_WINDOW_LABEL,
        "local-dictation:popover-placement",
        PopoverPlacementEvent {
            tail_x: placement.tail_x as f64 / scale,
            tail_on_top: placement.tail_on_top,
            hide_tail: placement.hide_tail,
        },
    )
    .map_err(|error| error.to_string())
}

#[tauri::command]
fn quick_popover_toggle(app: tauri::AppHandle) -> Result<(), String> {
    let popover = webview_window(&app, QUICK_POPOVER_WINDOW_LABEL)?;
    if popover.is_visible().map_err(|error| error.to_string())? {
        return set_window_visibility(&popover, false);
    }
    if !webview_window(&app, BUBBLE_WINDOW_LABEL)?
        .is_visible()
        .map_err(|error| error.to_string())?
    {
        return Ok(());
    }
    position_quick_popover(&app)?;
    set_window_visibility(&popover, true)
}

#[tauri::command]
fn quick_popover_hide(app: tauri::AppHandle) -> Result<(), String> {
    set_window_visibility(&webview_window(&app, QUICK_POPOVER_WINDOW_LABEL)?, false)
}

#[tauri::command]
fn current_window_visible(window: tauri::WebviewWindow) -> Result<bool, String> {
    Ok(window.is_visible().map_err(|error| error.to_string())?
        && !window.is_minimized().map_err(|error| error.to_string())?)
}

#[cfg(windows)]
fn startup_entry(
    key: &winreg::RegKey,
    command: &str,
    enabled: Option<bool>,
) -> std::io::Result<bool> {
    const NAME: &str = "Local Dictation";
    let current = match key.get_value::<String, _>(NAME) {
        Ok(value) => value,
        Err(error) if error.kind() == std::io::ErrorKind::NotFound => String::new(),
        Err(error) => return Err(error),
    };
    if let Some(enable) = enabled {
        if !current.is_empty() && current != command {
            return Err(std::io::Error::other(
                "A different installation owns this startup entry.",
            ));
        }
        if enable {
            if command.encode_utf16().count() >= 260 {
                return Err(std::io::Error::other(
                    "The installation path is too long for startup.",
                ));
            }
            key.set_value(NAME, &command)?;
        } else if current == command {
            key.delete_value(NAME)?;
        }
        return Ok(enable);
    }
    Ok(current == command)
}

#[tauri::command]
fn windows_startup(window: tauri::WebviewWindow, enabled: Option<bool>) -> Result<bool, String> {
    if window.label() != MAIN_WINDOW_LABEL {
        return Err("Change startup from Settings.".into());
    }
    #[cfg(windows)]
    {
        use winreg::{enums::*, RegKey};
        let exe = std::env::current_exe().map_err(|e| e.to_string())?;
        let command = format!(
            "\"{}\" --startup",
            exe.to_str().ok_or("Invalid installation path")?
        );
        let access = KEY_QUERY_VALUE | if enabled.is_some() { KEY_SET_VALUE } else { 0 };
        let key = RegKey::predef(HKEY_CURRENT_USER)
            .open_subkey_with_flags(r"Software\Microsoft\Windows\CurrentVersion\Run", access)
            .map_err(|e| e.to_string())?;
        startup_entry(&key, &command, enabled).map_err(|e| e.to_string())
    }
    #[cfg(not(windows))]
    Err("Windows only".into())
}

#[tauri::command]
fn open_latest_release(window: tauri::WebviewWindow, download: Option<bool>) -> Result<(), String> {
    if window.label() != MAIN_WINDOW_LABEL {
        return Err("Open updates from the main window.".into());
    }
    // No URL or command-line arguments come from the webview or release metadata.
    #[cfg(windows)]
    {
        use std::ptr::{null, null_mut};
        use windows_sys::{core::w, Win32::UI::Shell::ShellExecuteW};
        let url = if download == Some(true) {
            let root = window.path().resource_dir().map_err(|e| e.to_string())?;
            if root.join("cuda/cublas64_12.dll").is_file()
                || root.join("binaries/WebView2/msedgewebview2.exe").is_file()
            {
                w!("https://github.com/saroo98/local-dictation/releases/latest/download/Local-Dictation-x64-NVIDIA.exe")
            } else {
                w!("https://github.com/saroo98/local-dictation/releases/latest/download/Local-Dictation-x64-CPU.exe")
            }
        } else {
            w!("https://github.com/saroo98/local-dictation/releases/latest")
        };
        let result = unsafe { ShellExecuteW(null_mut(), w!("open"), url, null(), null(), 1) };
        if result as isize > 32 {
            return Ok(());
        }
    }
    Err("Could not open the release in your default browser.".into())
}

#[tauri::command]
async fn copy_transcript(window: tauri::WebviewWindow, text: String) -> Result<(), String> {
    #[cfg(windows)]
    {
        tauri::async_runtime::spawn_blocking(move || {
            let hwnd = window.hwnd().map_err(|error| error.to_string())?;
            windows_native::copy_transcript(hwnd.0 as _, &text)
        })
        .await
        .map_err(|error| error.to_string())?
    }
    #[cfg(not(windows))]
    {
        let _ = (window, text);
        Err("Native transcript copying requires Windows.".to_string())
    }
}

#[tauri::command]
async fn pick_export_folder(
    app: tauri::AppHandle,
    window: tauri::WebviewWindow,
) -> Result<Option<String>, String> {
    if window.label() != MAIN_WINDOW_LABEL {
        return Err("Choose the export folder from the main Settings window.".to_string());
    }
    let (sender, mut receiver) = tauri::async_runtime::channel(1);
    app.dialog()
        .file()
        .set_parent(&window)
        .set_title("Choose export folder")
        .pick_folder(move |selection| {
            let _ = sender.try_send(selection);
        });
    let selection = receiver
        .recv()
        .await
        .ok_or_else(|| "Export folder picker closed unexpectedly.".to_string())?;
    selection
        .map(|path| {
            path.into_path()
                .map(|path| path.to_string_lossy().into_owned())
                .map_err(|error| error.to_string())
        })
        .transpose()
}

fn refresh_utility_geometry(window: &tauri::Window) {
    let app = window.app_handle();
    if window.label() == BUBBLE_WINDOW_LABEL {
        if let Some(bubble) = app.get_webview_window(BUBBLE_WINDOW_LABEL) {
            if let (Ok(position), Ok(size)) =
                (bubble.outer_position(), physical_window_size(&bubble))
            {
                let point = WindowPoint::new(position.x, position.y);
                let clamped =
                    clamp_window_position(point, bubble_bounds(&bubble, point, size), size, 0);
                if clamped != point {
                    let _ = bubble.set_position(tauri::Position::Physical(
                        tauri::PhysicalPosition::new(clamped.x, clamped.y),
                    ));
                }
            }
        }
    }
    if app
        .get_webview_window(QUICK_POPOVER_WINDOW_LABEL)
        .is_some_and(|popover| popover.is_visible().unwrap_or(false))
    {
        let _ = position_quick_popover(app);
    }
}
#[tauri::command]
fn main_window_show(app: tauri::AppHandle, route: Option<String>) -> Result<(), String> {
    show_main_window_with_route(&app, route)
}

#[tauri::command]
fn app_hide_to_tray(app: tauri::AppHandle) -> Result<(), String> {
    hide_windows(
        &app,
        &[
            MAIN_WINDOW_LABEL,
            BUBBLE_WINDOW_LABEL,
            QUICK_POPOVER_WINDOW_LABEL,
        ],
    )
}

#[tauri::command]
async fn app_quit(app: tauri::AppHandle) -> Result<(), String> {
    if prepare_quit(&app)? {
        tauri::async_runtime::spawn_blocking(move || quit_backend_blocking(app))
            .await
            .map_err(|error| error.to_string())??;
    }
    Ok(())
}
#[cfg_attr(mobile, tauri::mobile_entry_point)]
pub fn run() {
    let main_minimized = AtomicBool::new(false);
    let mut secret = [0u8; 32];
    getrandom::fill(&mut secret).expect("Windows session randomness unavailable");
    let app = tauri::Builder::default()
        .manage(ModelToken(
            secret.iter().map(|b| format!("{b:02x}")).collect(),
        ))
        .manage(Mutex::new(BackendManager::default()))
        .plugin(tauri_plugin_single_instance::init(|app, _argv, _cwd| {
            let _ = show_main_window_with_route(app, None);
        }))
        .plugin(tauri_plugin_dialog::init())
        .setup(|app| {
            #[cfg(windows)]
            {
                let main = webview_window(app.handle(), MAIN_WINDOW_LABEL)?;
                windows_native::mark_app_window(main.hwnd()?.0 as _)?;
                if std::env::args_os().any(|arg| arg == "--startup") {
                    main.hide()?;
                }
                let bubble = webview_window(app.handle(), BUBBLE_WINDOW_LABEL)?;
                let popover = webview_window(app.handle(), QUICK_POPOVER_WINDOW_LABEL)?;
                for utility in [&bubble, &popover] {
                    utility.with_webview(|webview| {
                        if let Err(error) =
                            windows_native::configure_utility_webview(&webview.controller())
                        {
                            eprintln!(
                                "Could not disable browser commands in utility window: {error}"
                            );
                        }
                    })?;
                }
                let bubble_hwnd = bubble.hwnd()?.0 as _;
                windows_native::guard_utility_window(bubble_hwnd, std::ptr::null_mut())?;
                windows_native::guard_utility_window(popover.hwnd()?.0 as _, bubble_hwnd)?;
                // Windows can apply its default minimum width during creation,
                // before Tao's configured size constraints are active.
                bubble.set_size(tauri::LogicalSize::new(44.0, 44.0))?;
                windows_native::shape_bubble(bubble_hwnd)?;
            }
            setup_tray(app)?;
            Ok(())
        })
        .on_window_event(move |window, event| {
            let label = window.label();
            if matches!(
                label,
                MAIN_WINDOW_LABEL | BUBBLE_WINDOW_LABEL | QUICK_POPOVER_WINDOW_LABEL
            ) {
                if let WindowEvent::CloseRequested { api, .. } = event {
                    api.prevent_close();
                    if label == BUBBLE_WINDOW_LABEL {
                        let _ = bubble_hide(window.app_handle().clone());
                    } else if let Some(webview) = window.app_handle().get_webview_window(label) {
                        let _ = set_window_visibility(&webview, false);
                    }
                }
            }
            #[cfg(windows)]
            if label == BUBBLE_WINDOW_LABEL
                && matches!(
                    event,
                    WindowEvent::Resized(_) | WindowEvent::ScaleFactorChanged { .. }
                )
            {
                if let Ok(hwnd) = window.hwnd() {
                    let _ = windows_native::shape_bubble(hwnd.0 as _);
                }
            }
            if (label == BUBBLE_WINDOW_LABEL && matches!(event, WindowEvent::Moved(_)))
                || (matches!(label, BUBBLE_WINDOW_LABEL | QUICK_POPOVER_WINDOW_LABEL)
                    && matches!(
                        event,
                        WindowEvent::Resized(_) | WindowEvent::ScaleFactorChanged { .. }
                    ))
            {
                refresh_utility_geometry(window);
            }
            if label == MAIN_WINDOW_LABEL && matches!(event, WindowEvent::Resized(_)) {
                if let Ok(minimized) = window.is_minimized() {
                    if main_minimized.swap(minimized, Ordering::Relaxed) != minimized {
                        let visible = !minimized && window.is_visible().unwrap_or(false);
                        let _ = window.emit_to(label, "local-dictation:window-visibility", visible);
                    }
                }
            }
        })
        .invoke_handler(tauri::generate_handler![
            bridge_call,
            delete_model,
            microphone_levels,
            backend_health,
            backend_status,
            backend_start,
            backend_stop,
            backend_restart,
            bubble_show,
            bubble_restore,
            bubble_place,
            bubble_set_always_on_top,
            bubble_drag,
            bubble_hide,
            quick_popover_toggle,
            quick_popover_hide,
            current_window_visible,
            copy_transcript,
            open_latest_release,
            windows_startup,
            pick_export_folder,
            main_window_show,
            app_hide_to_tray,
            app_quit
        ])
        .build(tauri::generate_context!())
        .expect("error while building Local Dictation desktop shell");

    // The single-instance check completed in build(). Overlap backend startup with WebView creation.
    let _ = dispatch_lifecycle(app.handle(), LifecycleOperation::Start)
        .expect("could not reserve initial backend startup");
    let handle = app.handle().clone();
    thread::spawn(move || supervise_backend(handle));
    app.run(|_, _| {});
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::{collections::HashSet, net::TcpListener, sync::Barrier};

    #[cfg(windows)]
    #[test]
    fn startup_toggle_preserves_other_installations() {
        use winreg::{enums::*, RegKey};
        let root = RegKey::predef(HKEY_CURRENT_USER);
        let path = format!(r"Software\LocalDictationTest-{}", std::process::id());
        let (key, _) = root.create_subkey(&path).unwrap();
        let cmd = r#""C:\Example Folder\dictation.exe" --startup"#;
        assert!(!startup_entry(&key, cmd, None).unwrap());
        assert!(startup_entry(&key, cmd, Some(true)).unwrap());
        assert!(startup_entry(&key, "other", Some(false)).is_err());
        assert!(startup_entry(&key, cmd, None).unwrap());
        assert!(!startup_entry(&key, cmd, Some(false)).unwrap());
        assert!(!startup_entry(&key, cmd, None).unwrap());
        drop(key);
        root.delete_subkey(path).unwrap();
    }

    fn health_response(protocol_version: u32, launch_id: Option<&str>) -> String {
        serde_json::json!({ "ok": true, "data": {
            "version": "0.1.0", "pid": 42, "status": "idle", "protocol_version": protocol_version,
            "backend_owner": "api", "launch_id": launch_id, "model": "small", "language": "auto",
            "device": "cpu", "uptime_seconds": 1.0
        }})
        .to_string()
    }

    fn response_server(
        response: impl FnOnce(TcpStream) + Send + 'static,
    ) -> (SocketAddr, thread::JoinHandle<()>) {
        let listener = TcpListener::bind((Ipv4Addr::LOCALHOST, 0)).unwrap();
        let address = listener.local_addr().unwrap();
        let worker = thread::spawn(move || {
            let (mut socket, _) = listener.accept().unwrap();
            let mut byte = [0];
            while socket.read(&mut byte).unwrap_or(0) > 0 && byte[0] != b'\n' {}
            response(socket);
        });
        (address, worker)
    }

    #[test]
    fn backend_launch_strategy_uses_sidecar_before_python_fallback() {
        assert_eq!(
            choose_backend_launch_strategy(true, true, true),
            BackendLaunchStrategy::Sidecar
        );
        assert_eq!(
            choose_backend_launch_strategy(true, false, true),
            BackendLaunchStrategy::PythonFallback
        );
        assert_eq!(
            choose_backend_launch_strategy(false, false, true),
            BackendLaunchStrategy::MissingRequiredSidecar
        );
        assert_eq!(backend_sidecar_args(), ["--api"]);
    }

    #[test]
    fn recovery_backs_off_and_stops_after_three_failures() {
        let manager = Mutex::new(BackendManager::default());
        for attempts in 1..=3 {
            manager.lock().unwrap().schedule_recovery();
            assert!(!reserve_operation(&manager, LifecycleOperation::Recover).unwrap());
            manager.lock().unwrap().retry_at = Some(Instant::now());
            assert!(reserve_operation(&manager, LifecycleOperation::Recover).unwrap());
            let mut state = manager.lock().unwrap();
            assert_eq!(state.retries, attempts);
            assert!(state.retry_at.is_none());
            state.operation = None;
        }
        manager.lock().unwrap().schedule_recovery();
        assert!(manager.lock().unwrap().retry_at.is_none());
        assert!(reserve_operation(&manager, LifecycleOperation::Start).unwrap());
        assert_eq!(manager.lock().unwrap().retries, 0);
    }

    #[test]
    fn manual_stop_and_new_connections_cancel_scheduled_recovery() {
        let manager = Mutex::new(BackendManager::default());
        manager.lock().unwrap().retry_at = Some(Instant::now());
        assert!(reserve_operation(&manager, LifecycleOperation::Stop).unwrap());
        manager.lock().unwrap().operation = None;
        assert!(!reserve_operation(&manager, LifecycleOperation::Recover).unwrap());
        manager.lock().unwrap().retry_at = Some(Instant::now());
        let other = parse_backend_health(&health_response(4, Some("independent"))).unwrap();
        record_health(&manager, &other, None).unwrap();
        assert!(!reserve_operation(&manager, LifecycleOperation::Recover).unwrap());
    }

    #[cfg(windows)]
    #[test]
    fn an_unexpected_job_exit_schedules_one_recovery_without_touching_a_live_job() {
        let child = Arc::new(ManagedBackendChild {
            tree: windows_native::ManagedTree::test_fixture("worker"),
        });
        let manager = Mutex::new(BackendManager {
            child: Some(child.clone()),
            launch_id: Some("crashed".into()),
            started_at: Some(Instant::now() - Duration::from_secs(61)),
            reached_health: true,
            retries: 3,
            ..BackendManager::default()
        });
        assert!(refresh_managed_launch(&manager).unwrap().retry_at.is_none());
        assert!(!reserve_operation(&manager, LifecycleOperation::Recover).unwrap());
        child.terminate().unwrap();
        child.tree.wait_for_launcher_exit();
        assert!(wait_for_owned_exit(&child, Duration::from_secs(3)).unwrap());
        let snapshot = refresh_managed_launch(&manager).unwrap();
        assert!(!snapshot.owned());
        assert_eq!(snapshot.retries, 0);
        assert!(snapshot.retry_at.is_some());
        assert_eq!(current_backend_status(&manager).unwrap().status, "starting");
        let late = parse_backend_health(&health_response(4, Some("crashed"))).unwrap();
        record_health(&manager, &late, Some("crashed")).unwrap();
        assert_eq!(manager.lock().unwrap().retry_at, snapshot.retry_at);
        wait_for_recovery(&manager).unwrap();
        assert!(reserve_operation(&manager, LifecycleOperation::Recover).unwrap());
        assert!(!reserve_operation(&manager, LifecycleOperation::Recover).unwrap());
    }

    #[test]
    fn simultaneous_lifecycle_requests_reserve_exactly_one_worker() {
        let manager = Arc::new(Mutex::new(BackendManager::default()));
        let barrier = Arc::new(Barrier::new(8));
        let workers = (0..8)
            .map(|_| {
                let manager = Arc::clone(&manager);
                let barrier = Arc::clone(&barrier);
                thread::spawn(move || {
                    barrier.wait();
                    reserve_operation(&manager, LifecycleOperation::Start).unwrap()
                })
            })
            .collect::<Vec<_>>();
        let winners = workers
            .into_iter()
            .map(|worker| usize::from(worker.join().unwrap()))
            .sum::<usize>();
        assert_eq!(winners, 1);
        assert!(!reserve_operation(&manager, LifecycleOperation::Stop).unwrap());
        assert!(!reserve_operation(&manager, LifecycleOperation::Restart).unwrap());
    }

    #[test]
    fn quitting_rejects_new_lifecycle_work() {
        let manager = Mutex::new(BackendManager {
            quitting: true,
            ..BackendManager::default()
        });
        assert!(reserve_operation(&manager, LifecycleOperation::Start).is_err());
        assert!(reserve_operation(&manager, LifecycleOperation::Quit).unwrap());
    }

    #[cfg(windows)]
    #[test]
    fn quitting_before_health_stops_only_the_owned_job_without_a_shutdown_delay() {
        let independent = windows_native::ManagedTree::test_fixture("worker");
        let other = parse_backend_health(&health_response(4, Some("independent"))).unwrap();
        for health in [None, Some(&other)] {
            let snapshot = BackendManager {
                child: Some(Arc::new(ManagedBackendChild {
                    tree: windows_native::ManagedTree::test_fixture("worker"),
                })),
                launch_id: Some("starting".into()),
                quitting: true,
                ..BackendManager::default()
            };
            let manager = Mutex::new(snapshot.clone());
            let start = Instant::now();
            stop_managed_launch(&manager, &snapshot, health).unwrap();
            assert!(start.elapsed() < Duration::from_secs(3));
            assert!(!snapshot.child.as_ref().unwrap().running().unwrap());
            assert!(!manager.lock().unwrap().owned());
            assert!(independent.active_processes().unwrap() > 0);
        }
    }

    #[test]
    fn launch_identifiers_are_unique_within_a_session() {
        let identifiers = (0..100).map(|_| next_launch_id()).collect::<HashSet<_>>();
        assert_eq!(identifiers.len(), 100);
        assert!(identifiers.iter().all(|identifier| !identifier.is_empty()));
    }

    #[test]
    fn ownership_requires_a_nonempty_matching_launch_not_a_parent_pid() {
        assert!(launch_identity_matches(
            Some("owned-launch"),
            Some("owned-launch")
        ));
        assert!(!launch_identity_matches(
            Some("owned-launch"),
            Some("independent-launch")
        ));
        assert!(!launch_identity_matches(Some("owned-launch"), None));
        assert!(!launch_identity_matches(None, None));
        assert!(!launch_identity_matches(Some(""), Some("")));
    }

    #[test]
    fn health_preserves_scalar_owner_and_optional_launch_identity() {
        let mut response: serde_json::Value =
            serde_json::from_str(&health_response(4, None)).unwrap();
        response["data"]
            .as_object_mut()
            .unwrap()
            .remove("launch_id");
        let health = parse_backend_health(&response.to_string()).unwrap();
        assert_eq!(health.backend_owner, "api");
        assert_eq!(health.launch_id, None);
        let health = parse_backend_health(&health_response(4, Some("this-launch"))).unwrap();
        assert_eq!(health.launch_id.as_deref(), Some("this-launch"));
        let mut response: serde_json::Value =
            serde_json::from_str(&health_response(4, Some("this-launch"))).unwrap();
        response["data"]["loading"] = serde_json::json!(true);
        response["data"]["recording_ready"] = serde_json::json!(false);
        response["data"]["error"] = serde_json::json!("No local model available");
        let health = parse_backend_health(&response.to_string()).unwrap();
        let forwarded = serde_json::to_value(health).unwrap();
        assert_eq!(forwarded["loading"], true);
        assert_eq!(forwarded["recording_ready"], false);
        assert_eq!(forwarded["error"], "No local model available");
    }

    #[test]
    fn incompatible_protocol_and_malformed_health_remain_unhealthy() {
        let error = parse_backend_health(&health_response(3, Some("old-launch"))).unwrap_err();
        assert!(!error.unavailable);
        assert!(error.message.contains("expected 4"));
        let manager = BackendManager::default();
        assert_eq!(
            status_from_health_error(&error, &manager).status,
            "unhealthy"
        );
        let error = parse_backend_health("legacy text").unwrap_err();
        assert_eq!(
            status_from_health_error(&error, &manager).status,
            "unhealthy"
        );
    }

    #[test]
    fn slow_and_failed_start_statuses_are_finite_and_keep_metadata() {
        let mut manager = BackendManager {
            launch_kind: Some("sidecar".to_string()),
            started_at: Some(Instant::now() - Duration::from_secs(46)),
            ..BackendManager::default()
        };
        let status = status_starting(&manager);
        assert_eq!(status.status, "starting");
        assert_eq!(status.launch_kind.as_deref(), Some("sidecar"));
        manager.started_at = Some(Instant::now() - Duration::from_secs(121));
        let status = status_starting(&manager);
        assert_eq!(status.status, "error");
        assert!(status
            .last_error
            .as_deref()
            .unwrap()
            .contains("120 seconds"));
        manager.operation = Some(LifecycleOperation::Stop);
        assert_eq!(status_starting(&manager).status, "stopping");
        manager.operation = Some(LifecycleOperation::Restart);
        assert_eq!(status_starting(&manager).status, "starting");
        manager.operation = None;
        manager.reached_health = true;
        let unavailable = BridgeError {
            unavailable: true,
            message: "Connection refused".to_string(),
        };
        let disconnected = status_from_health_error(&unavailable, &manager);
        assert_eq!(disconnected.status, "unhealthy");
        assert!(disconnected.message.contains("stopped responding"));
    }

    #[test]
    fn missing_loopback_endpoint_allows_backend_startup() {
        let listener = std::net::TcpListener::bind("127.0.0.1:0").unwrap();
        let address = listener.local_addr().unwrap();
        drop(listener);
        let started = Instant::now();
        let error = bridge_request_at(address, r#"{"cmd":"health"}"#, CONTROL_TIMEOUT).unwrap_err();
        assert!(started.elapsed() < Duration::from_secs(1));
        assert!(
            error.unavailable,
            "Missing loopback endpoint was classified as an incompatible process: {error:?}"
        );
    }

    #[cfg(windows)]
    #[test]
    fn prelaunch_probe_releases_the_port_and_only_shortens_an_empty_port_check() {
        let listener = TcpListener::bind((Ipv4Addr::LOCALHOST, 0)).unwrap();
        let address = listener.local_addr().unwrap();
        assert!(!loopback_port_available(address));
        drop(listener);
        assert!(loopback_port_available(address));

        let start = Instant::now();
        let empty = health_before_start(address, false).unwrap_err();
        let fast = start.elapsed();
        let start = Instant::now();
        let owned = health_before_start(address, true).unwrap_err();
        let normal = start.elapsed();
        assert!(empty.unavailable && owned.unavailable);
        assert!(fast < CONNECT_TIMEOUT, "empty port check took {fast:?}");
        eprintln!("Empty loopback port: initial {fast:?}, owned {normal:?}");
        let _rebound = TcpListener::bind(address).unwrap();
    }

    #[test]
    fn prelaunch_health_waits_for_independent_backend_and_rejects_silent_listeners() {
        let (address, worker) = response_server(|mut socket| {
            thread::sleep(Duration::from_millis(100));
            writeln!(socket, "{}", health_response(4, None)).unwrap();
        });
        let health = health_before_start(address, false).unwrap();
        assert!(!status_ready(health, &BackendManager::default()).owned);
        worker.join().unwrap();

        let (address, worker) = response_server(|mut socket| {
            socket.set_read_timeout(Some(CONTROL_TIMEOUT * 2)).unwrap();
            let _ = socket.read(&mut [0]);
        });
        let error = health_before_start(address, false).unwrap_err();
        assert!(!error.unavailable);
        assert_eq!(
            status_from_health_error(&error, &BackendManager::default()).status,
            "unhealthy"
        );
        worker.join().unwrap();
    }

    #[test]
    fn connected_process_keeps_the_full_response_budget() {
        let (address, worker) = response_server(|mut socket| {
            thread::sleep(CONNECT_TIMEOUT + Duration::from_millis(50));
            socket.write_all(b"{\"ok\":true}\n").unwrap();
        });
        let response = bridge_request_at(address, "{}", CONTROL_TIMEOUT).unwrap();
        assert_eq!(response, r#"{"ok":true}"#);
        worker.join().unwrap();
    }

    #[test]
    fn microphone_levels_return_only_a_successful_numeric_or_null_map() {
        let levels =
            parse_microphone_levels(r#"{"ok":true,"data":{"usb":0.25,"offline":null}}"#).unwrap();
        assert_eq!(levels["usb"], Some(0.25));
        assert_eq!(levels["offline"], None);
        for reply in [
            r#"{"ok":true,"data":{"usb":"secret"}}"#,
            r#"{"ok":false,"data":{},"error":"secret"}"#,
            r#"{"ok":true}"#,
        ] {
            assert!(!parse_microphone_levels(reply)
                .unwrap_err()
                .contains("secret"));
        }
    }

    #[test]
    fn only_resource_commands_have_a_long_response_deadline() {
        assert_eq!(
            request_timeout(r#"{"cmd":"health","args":{}}"#).unwrap(),
            CONTROL_TIMEOUT
        );
        assert_eq!(
            request_timeout(r#"{"cmd":"set-settings","args":{}}"#).unwrap(),
            RESOURCE_LOAD_TIMEOUT
        );
        assert_eq!(
            request_timeout(r#"{"cmd":"retry-resources","args":{}}"#).unwrap(),
            RESOURCE_LOAD_TIMEOUT
        );
        assert!(request_timeout(r#"{"cmd":[]}"#).is_err());
        assert!(request_timeout(&"x".repeat(MAX_REQUEST_BYTES + 1)).is_err());
        assert!(request_timeout("{}\n{}").is_err());
    }

    #[test]
    fn tcp_bridge_bounds_large_and_truncated_responses() {
        let (address, worker) = response_server(|mut socket| {
            let _ = socket.write_all(&vec![b'x'; MAX_RESPONSE_BYTES + 1]);
        });
        let error = bridge_request_at(address, "{}", CONTROL_TIMEOUT).unwrap_err();
        assert!(error.message.contains("exceeds 1048576"));
        worker.join().unwrap();
        let (address, worker) = response_server(|mut socket| {
            let _ = socket.write_all(b"{\"ok\":true}");
        });
        let error = bridge_request_at(address, "{}", CONTROL_TIMEOUT).unwrap_err();
        assert!(error.message.contains("complete response"));
        worker.join().unwrap();
    }

    #[test]
    fn tcp_bridge_uses_a_total_deadline_despite_slow_partial_reads() {
        let (address, worker) = response_server(|mut socket| {
            for _ in 0..8 {
                if socket.write_all(b"x").is_err() {
                    break;
                }
                thread::sleep(Duration::from_millis(40));
            }
        });
        let started = Instant::now();
        let error = bridge_request_at(address, "{}", Duration::from_millis(100)).unwrap_err();
        assert!(
            !error.unavailable,
            "A connected but unresponsive process must not be treated as absent"
        );
        assert!(started.elapsed() < Duration::from_millis(500));
        worker.join().unwrap();
    }

    #[test]
    fn tcp_bridge_accepts_one_utf8_line_and_rejects_invalid_encoding() {
        let (address, worker) = response_server(|mut socket| {
            socket.write_all(b"{\"ok\":true}\n").unwrap();
        });
        assert_eq!(
            bridge_request_at(address, "{}", CONTROL_TIMEOUT).unwrap(),
            "{\"ok\":true}"
        );
        worker.join().unwrap();
        let (address, worker) = response_server(|mut socket| {
            socket.write_all(&[0xff, b'\n']).unwrap();
        });
        assert!(bridge_request_at(address, "{}", CONTROL_TIMEOUT)
            .unwrap_err()
            .message
            .contains("UTF-8"));
        worker.join().unwrap();
    }

    #[test]
    fn bubble_position_defaults_and_rejects_hidden_api_root() {
        let area = WorkArea::new(0, 0, 1920, 1080);
        let size = WindowSize::new(44, 44);
        let current = Some(WindowPoint::new(120, 90));
        assert_eq!(BubblePosition::Current.requested(current), current);
        for point in [None, Some(WindowPoint::new(-32000, -32000))] {
            assert_eq!(
                resolve_bubble_position(
                    BubblePosition::Startup(point).requested(current),
                    area,
                    size
                ),
                WindowPoint::new(1860, 1020)
            );
        }
    }

    #[test]
    fn bubble_placement_retains_a_secondary_monitor_and_clamps_a_removed_monitor() {
        let primary = WorkArea::new(0, 0, 1920, 1040);
        let secondary = WorkArea::new(-2560, -200, 2560, 1400);
        let saved = WindowPoint::new(-1500, 400);
        let area = select_work_area(saved, &[primary, secondary], primary);
        assert_eq!(area, secondary);
        assert_eq!(
            resolve_bubble_position(Some(saved), area, WindowSize::new(66, 66)),
            saved
        );
        let area = select_work_area(saved, &[primary], primary);
        assert_eq!(
            resolve_bubble_position(Some(saved), area, WindowSize::new(88, 88)),
            WindowPoint::new(0, 400)
        );
    }

    #[test]
    fn shared_monitor_edges_and_extreme_saved_points_do_not_pick_the_wrong_area() {
        let primary = WorkArea::new(0, 0, 1920, 1040);
        let secondary = WorkArea::new(-2560, 0, 2560, 1400);
        assert_eq!(
            select_work_area(WindowPoint::new(0, 200), &[secondary, primary], secondary),
            primary
        );
        assert_eq!(
            select_work_area(
                WindowPoint::new(i32::MAX, i32::MAX),
                &[secondary, primary],
                secondary
            ),
            primary
        );
    }

    #[test]
    fn a_drag_across_a_monitor_edge_follows_the_bubble_center() {
        let left = WorkArea::new(-1920, 0, 1920, 1040);
        let right = WorkArea::new(0, 0, 1920, 1040);
        for width in [44, 55, 66, 88] {
            let size = WindowSize::new(width, width);
            for (offset, expected, x) in [(-1, left, -width), (1, right, 0)] {
                let point = WindowPoint::new(offset - width / 2, 200);
                let area = select_work_area(point.window_center(size), &[left, right], left);
                assert_eq!(area, expected);
                assert_eq!(clamp_window_position(point, area, size, 0).x, x);
            }
        }
    }

    #[test]
    fn the_bubble_can_use_the_taskbar_and_all_corners_but_history_stays_in_the_work_area() {
        let screen = WorkArea::new(0, 0, 1920, 1080);
        let work = WorkArea::new(0, 0, 1920, 1032);
        for width in [44, 55, 66, 77, 88] {
            let size = WindowSize::new(width, width);
            for x in [0, 1920 - width] {
                for y in [0, 1080 - width] {
                    let point = WindowPoint::new(x, y);
                    assert_eq!(resolve_bubble_position(Some(point), screen, size), point);
                    let history = place_popover_for_bubble(
                        point,
                        size,
                        WindowSize::new(328, 240),
                        work,
                        WINDOW_SAFE_MARGIN,
                        1.0,
                    );
                    assert!((16..=1920 - 328 - 16).contains(&history.position.x));
                    assert!((16..=1032 - 240 - 16).contains(&history.position.y));
                }
            }
        }
    }

    #[test]
    fn placement_preview_reaches_edges_and_center_on_negative_origin_scaled_screens() {
        let display = WorkArea::new(-2560, -300, 2560, 1440);
        let size = WindowSize::new(66, 66);
        assert_eq!(
            bubble_at_percent(display, size, 0, 0),
            WindowPoint::new(-2560, -300)
        );
        assert_eq!(
            bubble_at_percent(display, size, 50, 50),
            WindowPoint::new(-1313, 387)
        );
        assert_eq!(
            bubble_at_percent(display, size, 100, 100),
            WindowPoint::new(-66, 1074)
        );
        assert_eq!(
            default_bubble_position(WorkArea::new(-2560, -300, 2560, 1368), size, 16),
            WindowPoint::new(-82, 986)
        );
    }

    #[test]
    fn physical_sizes_are_used_for_scaled_screen_bounds() {
        let area = WorkArea::new(100, 50, 1200, 800);
        assert_eq!(
            resolve_bubble_position(
                Some(WindowPoint::new(5000, 4000)),
                area,
                WindowSize::new(88, 88)
            ),
            WindowPoint::new(1212, 762)
        );
        assert_eq!(
            resolve_bubble_position(
                Some(WindowPoint::new(-400, 10)),
                area,
                WindowSize::new(88, 88)
            ),
            WindowPoint::new(100, 50)
        );
    }

    #[test]
    fn compact_window_sizes_match_the_native_configuration() {
        let config: serde_json::Value =
            serde_json::from_str(include_str!("../tauri.conf.json")).unwrap();
        let windows = config["app"]["windows"].as_array().unwrap();
        let main = windows
            .iter()
            .find(|w| w["label"] == MAIN_WINDOW_LABEL)
            .unwrap();
        assert_eq!(main["minWidth"], 480);
        assert_eq!(main["minHeight"], 420);
        let bubble = windows
            .iter()
            .find(|w| w["label"] == BUBBLE_WINDOW_LABEL)
            .unwrap();
        for property in ["width", "height", "minWidth", "minHeight"] {
            assert_eq!(bubble[property], 44);
        }
        assert_eq!(bubble["alwaysOnTop"], true);
        assert_eq!(bubble["focusable"], false);
        assert_eq!(bubble["transparent"], true);
        assert_eq!(bubble["backgroundColor"], serde_json::json!([0, 0, 0, 0]));
        let popover = windows
            .iter()
            .find(|w| w["label"] == QUICK_POPOVER_WINDOW_LABEL)
            .unwrap();
        assert_eq!(popover["width"], 328);
        assert_eq!(popover["height"], 240);
        assert_eq!(popover["minWidth"], popover["width"]);
        assert_eq!(popover["minHeight"], popover["height"]);
        assert_eq!(popover["focusable"], false);
        assert_eq!(popover["transparent"], true);
    }

    #[test]
    fn popover_placement_stays_visible_and_tail_converts_to_css_pixels() {
        let area = WorkArea::new(0, 0, 3840, 2120);
        for bubble in [WindowPoint::new(8, 1800), WindowPoint::new(3700, 1800)] {
            let placement = place_popover_for_bubble(
                bubble,
                WindowSize::new(112, 112),
                WindowSize::new(656, 480),
                area,
                16,
                2.0,
            );
            assert!(placement.position.x >= 16);
            assert!(placement.position.x + 656 <= area.right() - 16);
            assert!(!placement.tail_on_top);
            assert!(!placement.hide_tail);
            let css_tail = placement.tail_x as f64 / 2.0;
            assert!((16.0..=312.0).contains(&css_tail));
        }
    }

    #[test]
    fn popover_below_bubble_points_up_and_fits_the_destination_dpi() {
        let area = WorkArea::new(-1920, 0, 1920, 1040);
        let size = WindowSize::new(328, 240).scaled(1.5);
        let placement = place_popover_for_bubble(
            WindowPoint::new(-100, 16),
            WindowSize::new(84, 84),
            size,
            area,
            16,
            1.5,
        );
        assert_eq!(size, WindowSize::new(492, 360));
        assert_eq!(placement.position.y, 109);
        assert!(placement.position.x + size.width <= area.right() - 16);
        assert_eq!(placement.position.x + placement.tail_x, -58);
        assert!(placement.tail_on_top);
        assert!(!placement.hide_tail);
    }

    #[test]
    fn short_display_leaves_the_bubble_clear_for_a_second_right_click() {
        let area = WorkArea::new(-1366, 0, 1366, 696);
        let size = WindowSize::new(328, 240).scaled(1.5);
        for x in [-1100, -250] {
            let placement = place_popover_for_bubble(
                WindowPoint::new(x, 306),
                WindowSize::new(84, 84),
                size,
                area,
                16,
                1.5,
            );
            assert!(placement.hide_tail);
            let point = placement.position;
            assert!(point.x >= x + 84 + 9 || point.x + size.width + 9 <= x);
            assert_eq!(point.y + size.height / 2, 348);
            assert!(point.x >= area.x + 16 && point.x + size.width <= area.right() - 16);
        }

        let narrow = place_popover_for_bubble(
            WindowPoint::new(470, 306),
            WindowSize::new(84, 84),
            size,
            WorkArea::new(0, 0, 1024, 696),
            16,
            1.5,
        );
        assert!(narrow.position.x > 512 || narrow.position.x + size.width < 512);
    }
}
