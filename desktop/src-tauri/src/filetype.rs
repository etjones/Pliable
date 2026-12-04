//! Telling the system that project files open with this program, so a double-click starts it: registry entries for the
//! person on Windows, and a file type with a desktop entry in the person's data folder on Linux. Both name where the
//! program is now, so they are written again at every start. macOS reads the same from the app bundle's Info.plist.
#![allow(dead_code)] // each system uses its own part

use std::path::Path;

pub const MIME_TYPE: &str = "application/x-pliable-project";
const TYPE_NAME: &str = "Pliable project";
const WINDOWS_CLASS: &str = "Pliable.Project";

/// The registry keys under the person's own classes and each key's default value, for the program at `program`.
pub fn registry_entries(program: &str) -> Vec<(String, String)> {
    let classes = "HKCU\\Software\\Classes";
    vec![
        (format!("{classes}\\.plbl"), WINDOWS_CLASS.to_string()),
        (format!("{classes}\\{WINDOWS_CLASS}"), TYPE_NAME.to_string()),
        (format!("{classes}\\{WINDOWS_CLASS}\\DefaultIcon"), format!("\"{program}\",0")),
        (format!("{classes}\\{WINDOWS_CLASS}\\shell\\open\\command"), format!("\"{program}\" \"%1\"")),
    ]
}

/// The file type's description for the Linux file type database. A project file is a zip archive, and says so.
pub fn mime_package() -> String {
    format!(
        "<?xml version=\"1.0\" encoding=\"UTF-8\"?>\n<mime-info xmlns=\"http://www.freedesktop.org/standards/shared-mime-info\">\n  <mime-type type=\"{MIME_TYPE}\">\n    <comment>{TYPE_NAME}</comment>\n    <sub-class-of type=\"application/zip\"/>\n    <glob pattern=\"*.plbl\"/>\n  </mime-type>\n</mime-info>\n"
    )
}

/// `program` as one argument of a desktop entry's Exec line.
fn exec_quoted(program: &str) -> String {
    let mut out = String::from("\"");
    for c in program.chars() {
        if matches!(c, '"' | '`' | '$' | '\\') {
            out.push('\\');
        }
        if c == '%' {
            out.push('%');
        }
        out.push(c);
    }
    out.push('"');
    out
}

/// The desktop entry that opens project files with the program at `program`. It is kept out of the application menu:
/// its only job is the file type, and the person may already have a menu entry for the program.
pub fn desktop_entry(program: &str) -> String {
    [
        "[Desktop Entry]".to_string(),
        "Type=Application".to_string(),
        "Name=Pliable".to_string(),
        "Comment=Direct 3D modeling".to_string(),
        format!("Exec={} %f", exec_quoted(program)),
        "Icon=pliable".to_string(),
        format!("MimeType={MIME_TYPE};"),
        "NoDisplay=true".to_string(),
        "Terminal=false".to_string(),
        String::new(),
    ]
    .join("\n")
}

/// Write `contents` to `path` unless the file already holds them. True when it was written.
fn write_if_changed(path: &Path, contents: &[u8]) -> bool {
    if std::fs::read(path).is_ok_and(|old| old == contents) {
        return false;
    }
    let made = path.parent().map(std::fs::create_dir_all).transpose();
    match made.and_then(|_| std::fs::write(path, contents)) {
        Ok(()) => true,
        Err(e) => {
            eprintln!("Cannot write {}: {e}", path.display());
            false
        }
    }
}

/// Register the file type for the packaged program (an AppImage; a development build registers nothing).
#[cfg(target_os = "linux")]
pub fn register() {
    use std::path::PathBuf;
    use std::process::{Command, Stdio};
    let Some(program) = std::env::var_os("APPIMAGE").and_then(|p| p.into_string().ok()) else {
        return;
    };
    let base = std::env::var_os("XDG_DATA_HOME")
        .map(PathBuf::from)
        .or_else(|| std::env::var_os("HOME").map(|home| PathBuf::from(home).join(".local").join("share")));
    let Some(base) = base else {
        return;
    };
    let icon = base.join("icons").join("hicolor").join("128x128").join("apps").join("pliable.png");
    write_if_changed(&icon, include_bytes!("../icons/128x128.png"));
    let run = |tool: &str, folder: &Path| {
        let _ = Command::new(tool).arg(folder).stdout(Stdio::null()).stderr(Stdio::null()).status();
    };
    let mime = base.join("mime");
    if write_if_changed(&mime.join("packages").join("pliable-project.xml"), mime_package().as_bytes()) {
        run("update-mime-database", &mime);
    }
    let applications = base.join("applications");
    if write_if_changed(&applications.join("pliable-project.desktop"), desktop_entry(&program).as_bytes()) {
        run("update-desktop-database", &applications);
    }
}

/// Register the file type for the packaged program (a development build registers nothing).
#[cfg(windows)]
pub fn register() {
    use std::os::windows::process::CommandExt;
    use std::process::{Command, Stdio};
    if cfg!(debug_assertions) {
        return;
    }
    let Some(program) = std::env::current_exe().ok().and_then(|p| p.into_os_string().into_string().ok()) else {
        return;
    };
    for (key, value) in registry_entries(&program) {
        let _ = Command::new("reg")
            .args(["add", &key, "/ve", "/d", &value, "/f"])
            .creation_flags(0x0800_0000) // CREATE_NO_WINDOW
            .stdout(Stdio::null())
            .stderr(Stdio::null())
            .status();
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn the_registry_opens_project_files_with_the_program() {
        let entries = registry_entries("C:\\Apps\\Pliable\\Pliable.exe");
        assert_eq!(entries[0], ("HKCU\\Software\\Classes\\.plbl".to_string(), "Pliable.Project".to_string()));
        let command = &entries.iter().find(|(key, _)| key.ends_with("shell\\open\\command")).unwrap().1;
        assert_eq!(command, "\"C:\\Apps\\Pliable\\Pliable.exe\" \"%1\"");
        assert!(entries.iter().all(|(key, _)| key.starts_with("HKCU\\Software\\Classes\\")), "only the person's own keys");
    }

    #[test]
    fn the_desktop_entry_passes_the_file_and_stays_out_of_the_menu() {
        let entry = desktop_entry("/home/a b/Pliable $1.AppImage");
        assert!(entry.contains("\nExec=\"/home/a b/Pliable \\$1.AppImage\" %f\n"));
        assert!(entry.contains(&format!("\nMimeType={MIME_TYPE};\n")));
        assert!(entry.contains("\nNoDisplay=true\n"));
        assert_eq!(exec_quoted("/x/50%.AppImage"), "\"/x/50%%.AppImage\"");
    }

    #[test]
    fn the_file_type_matches_the_extension() {
        let package = mime_package();
        assert!(package.contains(&format!("<mime-type type=\"{MIME_TYPE}\">")));
        assert!(package.contains("<glob pattern=\"*.plbl\"/>"));
    }

    #[test]
    fn an_unchanged_file_is_not_written_again() {
        let folder = std::env::temp_dir().join(format!("pliable-filetype-test-{}", std::process::id()));
        let _ = std::fs::remove_dir_all(&folder);
        let file = folder.join("deep").join("entry");
        assert!(write_if_changed(&file, b"one"));
        assert!(!write_if_changed(&file, b"one"));
        assert!(write_if_changed(&file, b"two"));
        assert_eq!(std::fs::read(&file).unwrap(), b"two");
        std::fs::remove_dir_all(&folder).unwrap();
    }
}
