use std::{
    cell::Cell,
    collections::BTreeMap,
    ffi::{OsStr, OsString},
    mem::{size_of, zeroed},
    os::windows::{
        ffi::OsStrExt,
        io::{AsRawHandle, FromRawHandle, OwnedHandle},
    },
    path::Path,
    ptr::{null, null_mut},
};

use windows_sys::Win32::{
    Foundation::{
        GetLastError, GlobalFree, HGLOBAL, HWND, LPARAM, LRESULT, NO_ERROR, POINT, RECT, WPARAM,
    },
    Graphics::Gdi::{CreatePolyPolygonRgn, DeleteObject, SetWindowRgn, WINDING},
    System::{
        DataExchange::{CloseClipboard, EmptyClipboard, OpenClipboard, SetClipboardData},
        JobObjects::{
            AssignProcessToJobObject, CreateJobObjectW, JobObjectBasicAccountingInformation,
            JobObjectExtendedLimitInformation, QueryInformationJobObject, SetInformationJobObject,
            TerminateJobObject, JOBOBJECT_BASIC_ACCOUNTING_INFORMATION,
            JOBOBJECT_EXTENDED_LIMIT_INFORMATION, JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE,
        },
        Memory::{GlobalAlloc, GlobalLock, GlobalUnlock, GMEM_MOVEABLE, GMEM_ZEROINIT},
        Ole::CF_UNICODETEXT,
        Threading::{
            CreateProcessW, GetCurrentThreadId, GetExitCodeProcess, ResumeThread, TerminateProcess,
            WaitForSingleObject, CREATE_NO_WINDOW, CREATE_SUSPENDED, CREATE_UNICODE_ENVIRONMENT,
            PROCESS_INFORMATION, STARTUPINFOW,
        },
    },
    UI::{
        Shell::{DefSubclassProc, RemoveWindowSubclass, SetWindowSubclass},
        WindowsAndMessaging::{
            CallNextHookEx, EnumChildWindows, GetAncestor, GetWindowLongPtrW, GetWindowRect,
            GetWindowThreadProcessId, PostMessageW, RemovePropW, SetPropW, SetWindowPos,
            SetWindowsHookExW, UnhookWindowsHookEx, WindowFromPoint, GA_ROOT, GWLP_HINSTANCE,
            HC_ACTION, HHOOK, HWND_TOP, MA_NOACTIVATE, MSLLHOOKSTRUCT, SWP_NOACTIVATE,
            SWP_NOCOPYBITS, SWP_NOMOVE, SWP_NOSIZE, WH_MOUSE_LL, WINDOWPOS, WM_CLOSE, WM_CREATE,
            WM_LBUTTONDOWN, WM_MBUTTONDOWN, WM_MOUSEACTIVATE, WM_NCDESTROY, WM_PARENTNOTIFY,
            WM_RBUTTONDOWN, WM_SHOWWINDOW, WM_WINDOWPOSCHANGING, WM_XBUTTONDOWN,
        },
    },
};

/// The job is assigned while the initial thread is suspended, before a frozen
/// backend can create its worker. Closing the last job handle also owns cleanup
/// if the native shell exits unexpectedly.
#[derive(Debug)]
pub(crate) struct ManagedTree {
    job: OwnedHandle,
    process: OwnedHandle,
}

fn last_error(context: &str) -> String {
    format!("{context}: {}", std::io::Error::last_os_error())
}

struct ClipboardText(HGLOBAL);

impl Drop for ClipboardText {
    fn drop(&mut self) {
        unsafe { GlobalFree(self.0) };
    }
}

impl ClipboardText {
    fn new(text: &str) -> Result<Self, String> {
        if text.is_empty() || text.contains('\0') {
            return Err("The transcript is empty or contains a null character.".to_string());
        }
        let mut units = Vec::with_capacity(text.len() + 1);
        for unit in text.encode_utf16() {
            if unit == b'\n' as u16 && units.last() != Some(&(b'\r' as u16)) {
                units.push(b'\r' as u16);
            }
            units.push(unit);
        }
        units.push(0);
        unsafe {
            let handle = GlobalAlloc(
                GMEM_MOVEABLE | GMEM_ZEROINIT,
                std::mem::size_of_val(units.as_slice()),
            );
            if handle.is_null() {
                return Err(last_error("Could not allocate clipboard memory"));
            }
            let data = Self(handle);
            let buffer = GlobalLock(handle).cast::<u16>();
            if buffer.is_null() {
                return Err(last_error("Could not access clipboard memory"));
            }
            buffer.copy_from_nonoverlapping(units.as_ptr(), units.len());
            if GlobalUnlock(handle) == 0 && GetLastError() != NO_ERROR {
                return Err(last_error("Could not unlock clipboard memory"));
            }
            Ok(data)
        }
    }
}

pub(crate) fn copy_transcript(hwnd: HWND, text: &str) -> Result<(), String> {
    if hwnd.is_null() {
        return Err("No window is available to copy the transcript.".to_string());
    }
    // Prepare the full payload before taking the clipboard away from its current owner.
    let data = ClipboardText::new(text)?;
    for attempt in 0..6 {
        if attempt > 0 {
            std::thread::sleep(std::time::Duration::from_millis(20));
        }
        unsafe {
            if OpenClipboard(hwnd) == 0 {
                continue;
            }
            let copied = EmptyClipboard() != 0
                && !SetClipboardData(u32::from(CF_UNICODETEXT), data.0).is_null();
            let closed = CloseClipboard() != 0;
            if !copied {
                return Err("Windows could not copy the transcript. Try again.".to_string());
            }
            // SetClipboardData transferred ownership even if CloseClipboard failed.
            std::mem::forget(data);
            if !closed {
                return Err(last_error("Could not close the clipboard"));
            }
            return Ok(());
        }
    }
    Err("Clipboard is busy. Try copying again.".to_string())
}

fn wide(value: &OsStr) -> Result<Vec<u16>, String> {
    let mut encoded: Vec<u16> = value.encode_wide().collect();
    if encoded.contains(&0) {
        return Err("Backend launch argument contains a null character.".to_string());
    }
    encoded.push(0);
    Ok(encoded)
}

// Windows CRT argument quoting, including quotes and trailing backslashes.
fn quote_argument(value: &OsStr) -> Result<Vec<u16>, String> {
    let value = wide(value)?;
    let mut result = vec![b'"' as u16];
    let mut slashes = 0;
    for &unit in &value[..value.len() - 1] {
        if unit == b'\\' as u16 {
            slashes += 1;
            continue;
        }
        result.extend(std::iter::repeat_n(
            b'\\' as u16,
            slashes * if unit == b'"' as u16 { 2 } else { 1 },
        ));
        slashes = 0;
        if unit == b'"' as u16 {
            result.push(b'\\' as u16);
        }
        result.push(unit);
    }
    result.extend(std::iter::repeat_n(b'\\' as u16, slashes * 2));
    result.push(b'"' as u16);
    Ok(result)
}

fn environment_block(overrides: &[(&str, &str)]) -> Result<Vec<u16>, String> {
    let mut variables: BTreeMap<String, (OsString, OsString)> = std::env::vars_os()
        .map(|(key, value)| (key.to_string_lossy().to_uppercase(), (key, value)))
        .collect();
    for &(key, value) in overrides {
        variables.insert(
            key.to_uppercase(),
            (OsString::from(key), OsString::from(value)),
        );
    }
    let mut block = Vec::new();
    for (_, (key, value)) in variables {
        let mut entry = key;
        entry.push("=");
        entry.push(value);
        block.extend(wide(&entry)?);
    }
    block.push(0);
    Ok(block)
}

impl ManagedTree {
    pub(crate) fn spawn(
        executable: &Path,
        args: &[OsString],
        workdir: &Path,
        environment: &[(&str, &str)],
    ) -> Result<Self, String> {
        let application = wide(executable.as_os_str())?;
        let directory = wide(workdir.as_os_str())?;
        let mut command_line = quote_argument(executable.as_os_str())?;
        for arg in args {
            command_line.push(b' ' as u16);
            command_line.extend(quote_argument(arg)?);
        }
        command_line.push(0);
        let environment = environment_block(environment)?;

        // Each handle is owned exactly once; the job has neither breakaway flag.
        unsafe {
            let job = CreateJobObjectW(null(), null());
            if job.is_null() {
                return Err(last_error("Could not create backend job"));
            }
            let job = OwnedHandle::from_raw_handle(job);
            let mut limits: JOBOBJECT_EXTENDED_LIMIT_INFORMATION = zeroed();
            limits.BasicLimitInformation.LimitFlags = JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE;
            if SetInformationJobObject(
                job.as_raw_handle(),
                JobObjectExtendedLimitInformation,
                &limits as *const _ as *const _,
                size_of::<JOBOBJECT_EXTENDED_LIMIT_INFORMATION>() as u32,
            ) == 0
            {
                return Err(last_error("Could not configure backend job"));
            }

            let mut startup: STARTUPINFOW = zeroed();
            startup.cb = size_of::<STARTUPINFOW>() as u32;
            let mut information: PROCESS_INFORMATION = zeroed();
            if CreateProcessW(
                application.as_ptr(),
                command_line.as_mut_ptr(),
                null(),
                null(),
                0,
                CREATE_NO_WINDOW | CREATE_SUSPENDED | CREATE_UNICODE_ENVIRONMENT,
                environment.as_ptr() as *const _,
                directory.as_ptr(),
                &startup,
                &mut information,
            ) == 0
            {
                return Err(last_error("Could not start backend process"));
            }
            let process = OwnedHandle::from_raw_handle(information.hProcess);
            let thread = OwnedHandle::from_raw_handle(information.hThread);
            if AssignProcessToJobObject(job.as_raw_handle(), process.as_raw_handle()) == 0 {
                let error = last_error("Could not assign suspended backend to its job");
                // This is still our suspended process, so it cannot have descendants.
                TerminateProcess(process.as_raw_handle(), 1);
                WaitForSingleObject(process.as_raw_handle(), 5_000);
                return Err(error);
            }
            if ResumeThread(thread.as_raw_handle()) == u32::MAX {
                let error = last_error("Could not resume backend process");
                TerminateJobObject(job.as_raw_handle(), 1);
                WaitForSingleObject(process.as_raw_handle(), 5_000);
                return Err(error);
            }
            Ok(Self { job, process })
        }
    }

    /// Sleep in the kernel while the launcher lives. Workers may outlive it,
    /// so the caller must still check the whole job before starting a new one.
    pub(crate) fn wait_for_launcher_exit(&self) {
        unsafe {
            WaitForSingleObject(self.process.as_raw_handle(), u32::MAX);
        }
    }

    pub(crate) fn active_processes(&self) -> Result<u32, String> {
        unsafe {
            let mut accounting: JOBOBJECT_BASIC_ACCOUNTING_INFORMATION = zeroed();
            if QueryInformationJobObject(
                self.job.as_raw_handle(),
                JobObjectBasicAccountingInformation,
                &mut accounting as *mut _ as *mut _,
                size_of::<JOBOBJECT_BASIC_ACCOUNTING_INFORMATION>() as u32,
                null_mut(),
            ) == 0
            {
                return Err(last_error("Could not inspect backend job"));
            }
            Ok(accounting.ActiveProcesses)
        }
    }

    pub(crate) fn exit_description(&self) -> Result<String, String> {
        unsafe {
            let mut code = 0;
            if GetExitCodeProcess(self.process.as_raw_handle(), &mut code) == 0 {
                return Err(last_error("Could not inspect backend exit code"));
            }
            Ok(format!("exit code {code}"))
        }
    }

    pub(crate) fn terminate(&self) -> Result<(), String> {
        if unsafe { TerminateJobObject(self.job.as_raw_handle(), 1) } == 0 {
            return Err(last_error("Could not terminate owned backend job"));
        }
        Ok(())
    }
}

const UTILITY_SUBCLASS_ID: usize = 0x4C44;
const APP_MARKER_SUBCLASS_ID: usize = 0x4C45;
const APP_WINDOW_MARKER: windows_sys::core::PCWSTR =
    windows_sys::core::w!("LocalDictationNativeWindow");

unsafe extern "system" fn app_marker_proc(
    hwnd: HWND,
    message: u32,
    wparam: WPARAM,
    lparam: LPARAM,
    _id: usize,
    _data: usize,
) -> LRESULT {
    if message == WM_NCDESTROY {
        RemovePropW(hwnd, APP_WINDOW_MARKER);
        RemoveWindowSubclass(hwnd, Some(app_marker_proc), APP_MARKER_SUBCLASS_ID);
    }
    DefSubclassProc(hwnd, message, wparam, lparam)
}

/// Identifies our UI to an independently started backend, without granting it
/// ownership of the shell or backend process. The tag is removed on destruction.
pub(crate) fn mark_app_window(hwnd: HWND) -> Result<(), String> {
    unsafe {
        if GetWindowThreadProcessId(hwnd, null_mut()) != GetCurrentThreadId() {
            return Err("App window marker must run on the window's UI thread.".to_string());
        }
        if SetPropW(hwnd, APP_WINDOW_MARKER, 1usize as _) == 0 {
            return Err(last_error("Could not mark app window"));
        }
        if SetWindowSubclass(hwnd, Some(app_marker_proc), APP_MARKER_SUBCLASS_ID, 0) == 0 {
            let error = last_error("Could not manage app window marker");
            RemovePropW(hwnd, APP_WINDOW_MARKER);
            return Err(error);
        }
    }
    Ok(())
}

// A non-activating popup never gets a reliable focus-loss event. Windows calls
// the low-level hook on the installing UI thread, only while the popup is open.
#[derive(Clone, Copy)]
struct PopoverHook {
    popover: HWND,
    bubble: HWND,
    hook: HHOOK,
}

thread_local! {
    static POPOVER_HOOK: Cell<Option<PopoverHook>> = const { Cell::new(None) };
}

fn dismiss_on_click(button: u32, over_popover: bool, over_bubble: bool) -> bool {
    // The bubble's context menu toggles once on release.
    !over_popover && !(button == WM_RBUTTONDOWN && over_bubble)
}

unsafe extern "system" fn outside_click(code: i32, message: WPARAM, data: LPARAM) -> LRESULT {
    let button = message as u32;
    if code == HC_ACTION as i32
        && matches!(
            button,
            WM_LBUTTONDOWN | WM_RBUTTONDOWN | WM_MBUTTONDOWN | WM_XBUTTONDOWN
        )
    {
        if let Some(windows) = POPOVER_HOOK.get() {
            let point = (*(data as *const MSLLHOOKSTRUCT)).pt;
            let target = GetAncestor(WindowFromPoint(point), GA_ROOT);
            if dismiss_on_click(button, target == windows.popover, target == windows.bubble) {
                // Let the normal Tauri close handler hide and notify the renderer.
                PostMessageW(windows.popover, WM_CLOSE, 0, 0);
            }
        }
    }
    CallNextHookEx(null_mut(), code, message, data)
}

unsafe fn watch_outside_clicks(popover: HWND, bubble: HWND, visible: bool) {
    if !visible {
        if let Some(windows) = POPOVER_HOOK.take() {
            UnhookWindowsHookEx(windows.hook);
        }
    } else if POPOVER_HOOK.get().is_none() {
        let module = GetWindowLongPtrW(popover, GWLP_HINSTANCE) as _;
        let hook = SetWindowsHookExW(WH_MOUSE_LL, Some(outside_click), module, 0);
        if hook.is_null() {
            eprintln!(
                "{}",
                last_error("Could not watch for clicks outside quick history")
            );
        } else {
            POPOVER_HOOK.set(Some(PopoverHook {
                popover,
                bubble,
                hook,
            }));
        }
    }
}

unsafe extern "system" fn utility_window_proc(
    hwnd: HWND,
    message: u32,
    wparam: WPARAM,
    lparam: LPARAM,
    _id: usize,
    bubble: usize,
) -> LRESULT {
    if message == WM_MOUSEACTIVATE {
        // Keep the pointer event while preserving the external editor's activation.
        return MA_NOACTIVATE as LRESULT;
    }
    if message == WM_WINDOWPOSCHANGING && bubble == 0 && GetAncestor(hwnd, GA_ROOT) == hwnd {
        // Do not copy a stale backing surface under the translucent rim on
        // move or DPI change. Leave the child webview and popover alone.
        let pos = &mut *(lparam as *mut WINDOWPOS);
        if pos.flags & (SWP_NOMOVE | SWP_NOSIZE) != (SWP_NOMOVE | SWP_NOSIZE) {
            pos.flags |= SWP_NOCOPYBITS;
        }
    }
    if message == WM_PARENTNOTIFY && wparam as u16 == WM_CREATE as u16 {
        install_child_guard(lparam as HWND, 0);
    }
    if bubble != 0 && matches!(message, WM_SHOWWINDOW | WM_NCDESTROY) {
        watch_outside_clicks(
            hwnd,
            bubble as HWND,
            message == WM_SHOWWINDOW && wparam != 0,
        );
    }
    if message == WM_NCDESTROY {
        RemoveWindowSubclass(hwnd, Some(utility_window_proc), UTILITY_SUBCLASS_ID);
    }
    DefSubclassProc(hwnd, message, wparam, lparam)
}

unsafe extern "system" fn install_child_guard(hwnd: HWND, _data: LPARAM) -> i32 {
    // The helper must run on the owning UI thread, never a WebView renderer thread.
    if GetWindowThreadProcessId(hwnd, null_mut()) == GetCurrentThreadId() {
        SetWindowSubclass(hwnd, Some(utility_window_proc), UTILITY_SUBCLASS_ID, 0);
    }
    1
}

// Keep the transparent corners out of hit testing over other apps and the taskbar.
pub(crate) fn shape_bubble(hwnd: HWND) -> Result<(), String> {
    unsafe {
        let mut rect = RECT::default();
        if GetWindowRect(hwnd, &mut rect) == 0 {
            return Err(last_error("Could not measure bubble"));
        }
        // Keep the hit region symmetric at fractional DPI. The webview fades
        // to zero inside this boundary, so the binary clip never cuts the rim.
        let width = rect.right - rect.left;
        let height = rect.bottom - rect.top;
        if width <= 0 || height <= 0 {
            return Err("The bubble has no drawable area.".into());
        }
        let radius = f64::from(height) / 2.0;
        let mut rows = Vec::with_capacity(height as usize * 4);
        for y in 0..height {
            let dy = f64::from(y) + 0.5 - radius;
            let span = (radius * radius - dy * dy).sqrt() * f64::from(width) / f64::from(height);
            let left = (f64::from(width) / 2.0 - span).round() as i32;
            let right = width - left;
            rows.extend([
                POINT { x: left, y },
                POINT { x: right, y },
                POINT { x: right, y: y + 1 },
                POINT { x: left, y: y + 1 },
            ]);
        }
        let counts = vec![4; height as usize];
        let region = CreatePolyPolygonRgn(rows.as_ptr(), counts.as_ptr(), height, WINDING);
        if region.is_null() {
            return Err(last_error("Could not shape bubble"));
        }
        // Windows owns the region only after a successful call.
        if SetWindowRgn(hwnd, region, 1) == 0 {
            let error = last_error("Could not apply bubble shape");
            DeleteObject(region);
            return Err(error);
        }
    }
    Ok(())
}

// Raise within the current topmost or normal band without activating the window.
pub(crate) fn raise_bubble(hwnd: HWND) -> Result<(), String> {
    if unsafe {
        SetWindowPos(
            hwnd,
            HWND_TOP,
            0,
            0,
            0,
            0,
            SWP_NOACTIVATE | SWP_NOMOVE | SWP_NOSIZE,
        )
    } == 0
    {
        return Err(last_error("Could not bring bubble forward"));
    }
    Ok(())
}

/// Browser print preview is modal. On the 44px bubble even its close button
/// is outside the viewport. Keep native browser commands out of both popups.
pub(crate) fn configure_utility_webview(
    controller: &webview2_com::Microsoft::Web::WebView2::Win32::ICoreWebView2Controller,
) -> windows_core::Result<()> {
    use webview2_com::Microsoft::Web::WebView2::Win32::ICoreWebView2Settings3;
    use windows_core::Interface;

    unsafe {
        let settings = controller.CoreWebView2()?.Settings()?;
        settings.SetAreDefaultContextMenusEnabled(false)?;
        settings
            .cast::<ICoreWebView2Settings3>()?
            .SetAreBrowserAcceleratorKeysEnabled(false)
    }
}

/// Called on Tauri's UI thread, after the WebView is created and before show.
pub(crate) fn guard_utility_window(hwnd: HWND, bubble: HWND) -> Result<(), String> {
    mark_app_window(hwnd)?;
    unsafe {
        if GetWindowThreadProcessId(hwnd, null_mut()) != GetCurrentThreadId() {
            return Err("Utility activation guard must run on the window's UI thread.".to_string());
        }
        if SetWindowSubclass(
            hwnd,
            Some(utility_window_proc),
            UTILITY_SUBCLASS_ID,
            bubble as usize,
        ) == 0
        {
            return Err(last_error("Could not protect utility window activation"));
        }
        EnumChildWindows(hwnd, Some(install_child_guard), 0);
    }
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::{
        process::Command,
        thread,
        time::{Duration, Instant},
    };

    #[test]
    fn bubble_region_and_z_order_work_without_showing_or_activating_a_window() {
        use windows_sys::{
            core::w,
            Win32::{
                Graphics::Gdi::{CreateRectRgn, GetWindowRgn, PtInRegion},
                UI::WindowsAndMessaging::{
                    CreateWindowExW, DestroyWindow, IsWindowVisible, GWL_EXSTYLE, HWND_NOTOPMOST,
                    HWND_TOPMOST, WS_EX_NOACTIVATE, WS_EX_TOPMOST, WS_POPUP,
                },
            },
        };
        unsafe {
            let hwnd = CreateWindowExW(
                WS_EX_NOACTIVATE | WS_EX_TOPMOST,
                w!("STATIC"),
                null(),
                WS_POPUP,
                0,
                0,
                44,
                44,
                null_mut(),
                null_mut(),
                null_mut(),
                null(),
            );
            assert!(!hwnd.is_null());
            for (order, pinned, size) in [
                (HWND_TOPMOST, true, 44),
                (HWND_NOTOPMOST, false, 53),
                (HWND_NOTOPMOST, false, 55),
                (HWND_TOPMOST, true, 66),
                (HWND_NOTOPMOST, false, 77),
                (HWND_TOPMOST, true, 88),
                (HWND_NOTOPMOST, false, 110),
                (HWND_TOPMOST, true, 132),
            ] {
                assert_ne!(
                    SetWindowPos(hwnd, order, 0, 0, size, size, SWP_NOACTIVATE),
                    0
                );
                shape_bubble(hwnd).unwrap();
                raise_bubble(hwnd).unwrap();
                let region = CreateRectRgn(0, 0, 0, 0);
                assert_ne!(GetWindowRgn(hwnd, region), 0);
                // The old outer fringe exposed white pixels at these locations.
                if size == 44 {
                    for (x, y) in [(2, 10), (1, 12), (0, 28)] {
                        assert_eq!(PtInRegion(region, x, y), 0);
                    }
                }
                // Compare pixel centers in half-pixel units for odd sizes too.
                let distance = |p: i32| 2 * p + 1 - size;
                for y in 0..size {
                    for x in 0..size {
                        assert_eq!(
                            PtInRegion(region, x, y) != 0,
                            distance(x).pow(2) + distance(y).pow(2) < size * size,
                            "pixel ({x}, {y}) in a {size}px bubble"
                        );
                    }
                }
                DeleteObject(region);
                assert_eq!(
                    GetWindowLongPtrW(hwnd, GWL_EXSTYLE) as u32 & WS_EX_TOPMOST != 0,
                    pinned
                );
                assert_eq!(IsWindowVisible(hwnd), 0);
            }
            DestroyWindow(hwnd);
        }
    }

    #[test]
    fn clipboard_payload_uses_terminated_unicode_without_opening_the_clipboard() {
        use windows_sys::Win32::System::Memory::GlobalSize;
        assert!(ClipboardText::new("").is_err());
        assert!(ClipboardText::new("cut\0off").is_err());
        let text = ClipboardText::new("one\n📝\r\nسلام").unwrap();
        let expected: Vec<_> = "one\r\n📝\r\nسلام\0".encode_utf16().collect();
        unsafe {
            assert!(GlobalSize(text.0) >= std::mem::size_of_val(expected.as_slice()));
            let buffer = GlobalLock(text.0).cast::<u16>();
            assert!(!buffer.is_null());
            assert_eq!(std::slice::from_raw_parts(buffer, expected.len()), expected);
            GlobalUnlock(text.0);
        }
    }

    #[test]
    fn windows_argument_quoting_preserves_spaces_quotes_and_backslashes() {
        let quoted = quote_argument(OsStr::new("a b\\\"c\\")).unwrap();
        assert_eq!(String::from_utf16(&quoted).unwrap(), "\"a b\\\\\\\"c\\\\\"");
        assert!(quote_argument(OsStr::new("bad\0argument")).is_err());
    }

    #[test]
    fn popup_dismisses_outside_clicks_except_the_bubble_toggle() {
        for button in [
            WM_LBUTTONDOWN,
            WM_RBUTTONDOWN,
            WM_MBUTTONDOWN,
            WM_XBUTTONDOWN,
        ] {
            assert!(!dismiss_on_click(button, true, false));
            assert!(dismiss_on_click(button, false, false));
            assert_eq!(
                dismiss_on_click(button, false, true),
                button != WM_RBUTTONDOWN
            );
        }
    }

    #[test]
    fn activation_guard_covers_real_native_parent_and_child_windows() {
        use windows_sys::Win32::UI::WindowsAndMessaging::{
            CreateWindowExW, DestroyWindow, GetPropW, SendMessageW, WS_CHILD, WS_EX_NOACTIVATE,
            WS_POPUP,
        };
        let class = wide(OsStr::new("STATIC")).unwrap();
        unsafe {
            let parent = CreateWindowExW(
                WS_EX_NOACTIVATE,
                class.as_ptr(),
                null(),
                WS_POPUP,
                0,
                0,
                56,
                56,
                null_mut(),
                null_mut(),
                null_mut(),
                null(),
            );
            assert!(!parent.is_null());
            let create_child = || {
                CreateWindowExW(
                    0,
                    class.as_ptr(),
                    null(),
                    WS_CHILD,
                    0,
                    0,
                    56,
                    56,
                    parent,
                    null_mut(),
                    null_mut(),
                    null(),
                )
            };
            let child = create_child();
            assert!(!child.is_null());
            guard_utility_window(parent, null_mut()).unwrap();
            let new_child = create_child();
            assert!(!new_child.is_null());
            let marker = wide(OsStr::new("LocalDictationNativeWindow")).unwrap();
            assert_eq!(GetPropW(parent, marker.as_ptr()) as usize, 1);
            for (hwnd, flags, discard) in [
                (parent, SWP_NOSIZE, true),
                (parent, SWP_NOMOVE, true),
                (parent, SWP_NOSIZE | SWP_NOMOVE, false),
                (child, SWP_NOSIZE, false),
            ] {
                let mut pos = WINDOWPOS {
                    hwnd,
                    flags,
                    ..Default::default()
                };
                SendMessageW(hwnd, WM_WINDOWPOSCHANGING, 0, (&mut pos as *mut _) as isize);
                assert_eq!(pos.flags & SWP_NOCOPYBITS != 0, discard);
            }
            assert_eq!(
                SendMessageW(parent, WM_MOUSEACTIVATE, parent as usize, 0),
                MA_NOACTIVATE as isize
            );
            assert_eq!(
                SendMessageW(child, WM_MOUSEACTIVATE, parent as usize, 0),
                MA_NOACTIVATE as isize
            );
            assert_eq!(
                SendMessageW(new_child, WM_MOUSEACTIVATE, parent as usize, 0),
                MA_NOACTIVATE as isize
            );
            assert_ne!(DestroyWindow(parent), 0);
        }
    }

    impl ManagedTree {
        pub(crate) fn test_fixture(role: &str) -> Self {
            let executable = std::env::current_exe().unwrap();
            Self::spawn(
                &executable,
                &[
                    OsString::from("--exact"),
                    OsString::from("windows_native::tests::controlled_process_fixture"),
                    OsString::from("--ignored"),
                ],
                executable.parent().unwrap(),
                &[("LOCAL_DICTATION_TEST_PROCESS", role)],
            )
            .unwrap()
        }
    }

    #[test]
    fn job_tracks_worker_after_parent_exit_and_terminates_only_its_tree() {
        let tree = ManagedTree::test_fixture("parent");
        let independent = ManagedTree::test_fixture("worker");
        let deadline = Instant::now() + Duration::from_secs(5);
        loop {
            if tree.exit_description().unwrap() != "exit code 259" {
                break;
            }
            assert!(Instant::now() < deadline, "controlled parent did not exit");
            thread::sleep(Duration::from_millis(20));
        }
        assert!(
            tree.active_processes().unwrap() > 0,
            "worker escaped its job"
        );
        tree.terminate().unwrap();
        let deadline = Instant::now() + Duration::from_secs(5);
        while tree.active_processes().unwrap() != 0 {
            assert!(
                Instant::now() < deadline,
                "owned worker survived termination"
            );
            thread::sleep(Duration::from_millis(20));
        }
        assert!(independent.active_processes().unwrap() > 0);
    }

    #[test]
    #[ignore = "controlled subprocess fixture; invoked by the managed-job test"]
    fn controlled_process_fixture() {
        match std::env::var("LOCAL_DICTATION_TEST_PROCESS").as_deref() {
            Ok("parent") => {
                let mut child = Command::new(std::env::current_exe().unwrap());
                child
                    .args([
                        "--exact",
                        "windows_native::tests::controlled_process_fixture",
                        "--ignored",
                    ])
                    .env("LOCAL_DICTATION_TEST_PROCESS", "worker");
                use std::os::windows::process::CommandExt;
                child.creation_flags(CREATE_NO_WINDOW).spawn().unwrap();
                thread::sleep(Duration::from_millis(100));
            }
            Ok("worker") => thread::sleep(Duration::from_secs(20)),
            _ => panic!("fixture must be launched by the managed-job test"),
        }
    }
}
