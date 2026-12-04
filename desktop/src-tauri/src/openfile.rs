//! Opening a project file the system hands to the program: a file named on the command line (a double-click on Windows
//! and Linux), a file the system asks a running program to open (macOS), and a file passed on by a second copy that was
//! started with one. The page opens it as its own Open command does, so unsaved work is asked about first.

use std::ffi::OsString;
use std::fs;
use std::io::{BufRead, BufReader, Read, Write};
use std::net::{SocketAddr, TcpListener, TcpStream};
use std::path::{Path, PathBuf};
use std::sync::atomic::{AtomicBool, AtomicU16, Ordering};
use std::sync::Mutex;
use std::time::Duration;

use tauri::Manager;
use tauri_plugin_dialog::DialogExt;

use crate::{is_project, js_string, HOST};

/// In the data folder: the port on which the running program takes files from later copies.
const PORT_FILE: &str = "open-port";
const HAND_OVER_TIMEOUT: Duration = Duration::from_secs(2);
const ACCEPTED: &str = "opening";
const REFUSED: &str = "refused";
const LONGEST_REQUEST: u64 = 8192;

/// The project file waiting to be opened, whether the core's page is loaded, and the port files are taken on.
#[derive(Default)]
pub struct Opening {
    waiting: Mutex<Option<PathBuf>>,
    page_loaded: AtomicBool,
    port: AtomicU16,
}

/// The project file named on the command line: the first argument after the program that is an existing .plbl file.
pub fn project_argument(args: impl IntoIterator<Item = OsString>, folder: &Path) -> Option<PathBuf> {
    args.into_iter()
        .skip(1)
        .map(|arg| folder.join(arg))
        .find(|path| is_project(path) && path.is_file())
}

/// `bytes` in base64 (the page's open request takes the file that way).
pub fn base64(bytes: &[u8]) -> String {
    const LETTERS: &[u8; 64] = b"ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/";
    let mut out = String::with_capacity(bytes.len().div_ceil(3) * 4);
    for chunk in bytes.chunks(3) {
        let group = [chunk[0], *chunk.get(1).unwrap_or(&0), *chunk.get(2).unwrap_or(&0)];
        let bits = u32::from(group[0]) << 16 | u32::from(group[1]) << 8 | u32::from(group[2]);
        for place in 0..4 {
            if place <= chunk.len() {
                out.push(LETTERS[(bits >> (18 - 6 * place) & 63) as usize] as char);
            } else {
                out.push('=');
            }
        }
    }
    out
}

/// The script that gives the page a project file. A page that is not ready to take it yet finds it when it is (shellopen.ts).
pub fn open_script(name: &str, data: &str) -> String {
    format!(
        "(function(n,d){{if(window.__pliableOpenProject)window.__pliableOpenProject(n,d);else window.__pliablePendingOpen=[n,d];}})({},{})",
        js_string(name),
        js_string(data)
    )
}

/// Open `path` in the window, now or as soon as the core's page has loaded. A later file replaces one still waiting.
pub fn open(app: &tauri::AppHandle, path: PathBuf) {
    *app.state::<Opening>().waiting.lock().unwrap() = Some(path);
    deliver(app);
}

/// The core's page has loaded: a file that was waiting for it is opened.
pub fn page_loaded(app: &tauri::AppHandle) {
    app.state::<Opening>().page_loaded.store(true, Ordering::SeqCst);
    deliver(app);
}

fn deliver(app: &tauri::AppHandle) {
    let opening = app.state::<Opening>();
    if !opening.page_loaded.load(Ordering::SeqCst) {
        return;
    }
    let Some(path) = opening.waiting.lock().unwrap().take() else {
        return;
    };
    let Some(window) = app.get_webview_window("main") else {
        return;
    };
    let name = path.file_name().and_then(|n| n.to_str()).unwrap_or("project.plbl");
    match fs::read(&path) {
        Ok(bytes) => {
            let _ = window.eval(open_script(name, &base64(&bytes)));
            let _ = window.unminimize();
            let _ = window.set_focus();
        }
        Err(e) => {
            app.dialog()
                .message(format!("Cannot open {}: {e}", path.display()))
                .title("Pliable")
                .parent(&window)
                .show(|_| {});
        }
    }
}

fn address(port: u16) -> SocketAddr {
    format!("{HOST}:{port}").parse().expect("valid address")
}

/// Give `project` to the copy of the program that is already running from the same data folder. False when there is
/// none (or it does not answer in time), and then this copy opens the file itself.
pub fn hand_to_running(data: &Path, project: &Path) -> bool {
    let port = fs::read_to_string(data.join(PORT_FILE))
        .ok()
        .and_then(|text| text.trim().parse::<u16>().ok());
    port.is_some_and(|port| send(port, project))
}

fn send(port: u16, project: &Path) -> bool {
    let Some(path) = project.to_str().filter(|p| !p.contains('\n')) else {
        return false;
    };
    let Ok(mut stream) = TcpStream::connect_timeout(&address(port), HAND_OVER_TIMEOUT) else {
        return false;
    };
    let _ = stream.set_read_timeout(Some(HAND_OVER_TIMEOUT));
    let _ = stream.set_write_timeout(Some(HAND_OVER_TIMEOUT));
    if stream.write_all(format!("{path}\n").as_bytes()).is_err() {
        return false;
    }
    let mut answer = String::new();
    let _ = BufReader::new(stream.take(LONGEST_REQUEST)).read_line(&mut answer);
    answer.trim() == ACCEPTED
}

/// Take project files from later copies of the program: each sends one path, and `open` is called with it when it names
/// an existing project file. The port is written in the data folder, where a later copy looks for it. Returns the port.
pub fn listen(data: &Path, open: impl Fn(PathBuf) + Send + 'static) -> std::io::Result<u16> {
    let listener = TcpListener::bind(address(0))?;
    let port = listener.local_addr()?.port();
    fs::create_dir_all(data)?;
    fs::write(data.join(PORT_FILE), port.to_string())?;
    std::thread::spawn(move || {
        for stream in listener.incoming().flatten() {
            let _ = stream.set_read_timeout(Some(HAND_OVER_TIMEOUT));
            let mut line = String::new();
            let read = BufReader::new((&stream).take(LONGEST_REQUEST)).read_line(&mut line);
            let path = PathBuf::from(line.trim_end_matches(['\r', '\n']));
            let wanted = read.is_ok() && path.is_absolute() && is_project(&path) && path.is_file();
            let _ = (&stream).write_all(format!("{}\n", if wanted { ACCEPTED } else { REFUSED }).as_bytes());
            if wanted {
                open(path);
            }
        }
    });
    Ok(port)
}

/// Start taking files from later copies, opening each in the window.
pub fn listen_for_window(app: &tauri::AppHandle, data: &Path) {
    let handle = app.clone();
    match listen(data, move |path| open(&handle, path)) {
        Ok(port) => app.state::<Opening>().port.store(port, Ordering::SeqCst),
        Err(e) => eprintln!("Cannot take files from later copies of the program: {e}"),
    }
}

/// The program is ending: later copies must not look for it. Another copy's port (started since) is left alone.
pub fn stop_listening(app: &tauri::AppHandle, data: &Path) {
    let port = app.state::<Opening>().port.load(Ordering::SeqCst);
    let file = data.join(PORT_FILE);
    if port != 0 && fs::read_to_string(&file).is_ok_and(|text| text.trim() == port.to_string()) {
        let _ = fs::remove_file(file);
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::sync::mpsc;

    fn scratch(name: &str) -> PathBuf {
        let folder = std::env::temp_dir().join(format!("pliable-open-test-{}-{name}", std::process::id()));
        let _ = fs::remove_dir_all(&folder);
        fs::create_dir_all(&folder).unwrap();
        folder
    }

    #[test]
    fn base64_pads_short_groups() {
        assert_eq!(base64(b""), "");
        assert_eq!(base64(b"f"), "Zg==");
        assert_eq!(base64(b"fo"), "Zm8=");
        assert_eq!(base64(b"foo"), "Zm9v");
        assert_eq!(base64(b"foobar"), "Zm9vYmFy");
        assert_eq!(base64(&[0xfb, 0xff, 0xfe]), "+//+");
    }

    #[test]
    fn the_first_existing_project_on_the_command_line_is_opened() {
        let folder = scratch("argument");
        fs::write(folder.join("part.plbl"), b"x").unwrap();
        fs::write(folder.join("part.step"), b"x").unwrap();
        let args = |list: &[&str]| project_argument(list.iter().map(OsString::from), &folder);
        assert_eq!(args(&["Pliable", "part.plbl"]), Some(folder.join("part.plbl")));
        assert_eq!(args(&["Pliable", "--flag", "part.plbl"]), Some(folder.join("part.plbl")));
        assert_eq!(args(&["part.plbl"]), None, "the program's own name is not a file to open");
        assert_eq!(args(&["Pliable", "part.step"]), None);
        assert_eq!(args(&["Pliable", "missing.plbl"]), None);
        assert_eq!(args(&["Pliable"]), None);
        fs::remove_dir_all(&folder).unwrap();
    }

    #[test]
    fn the_script_keeps_the_file_for_a_page_that_is_not_ready() {
        let script = open_script("a \"b\".plbl", "Zm9v");
        assert!(script.contains("window.__pliableOpenProject(n,d)"));
        assert!(script.contains("window.__pliablePendingOpen=[n,d]"));
        assert!(script.ends_with("(\"a \\\"b\\\".plbl\",\"Zm9v\")"));
    }

    #[test]
    fn a_later_copy_hands_its_file_to_the_running_one() {
        let folder = scratch("hand-over");
        let project = folder.join("part.plbl");
        fs::write(&project, b"x").unwrap();
        assert!(!hand_to_running(&folder, &project), "nothing is running yet");
        let (opened, receiver) = mpsc::channel();
        let port = listen(&folder, move |path| opened.send(path).unwrap()).unwrap();
        assert_eq!(fs::read_to_string(folder.join(PORT_FILE)).unwrap(), port.to_string());
        assert!(hand_to_running(&folder, &project));
        assert_eq!(receiver.recv_timeout(Duration::from_secs(5)).unwrap(), project);
        assert!(!hand_to_running(&folder, &folder.join("missing.plbl")));
        assert!(!hand_to_running(&folder, &folder.join("part.step")));
        assert!(receiver.try_recv().is_err(), "a refused file is not opened");
        fs::remove_dir_all(&folder).unwrap();
    }

    #[test]
    fn a_port_nothing_listens_on_is_not_a_running_copy() {
        let folder = scratch("stale");
        let unused = TcpListener::bind(address(0)).unwrap().local_addr().unwrap().port();
        fs::write(folder.join(PORT_FILE), unused.to_string()).unwrap();
        fs::write(folder.join("part.plbl"), b"x").unwrap();
        assert!(!hand_to_running(&folder, &folder.join("part.plbl")));
        fs::write(folder.join(PORT_FILE), "not a port").unwrap();
        assert!(!hand_to_running(&folder, &folder.join("part.plbl")));
        fs::remove_dir_all(&folder).unwrap();
    }
}
