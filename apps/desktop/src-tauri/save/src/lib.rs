//! A download written piece by piece, so a big file is never held in memory. It is written
//! beside its final place as `name.part` and gets its name only when the whole of it is there;
//! dropped before that (cancelled, failed, the app quit in an orderly way) it is removed.

use std::fs::{File, OpenOptions};
use std::io::{self, Write};
use std::path::{Path, PathBuf};

/// `dir/name`, or `dir/name (1).ext` and so on when the name is taken.
pub fn free_path(dir: &Path, name: &str) -> PathBuf {
    let (stem, ext) = match name.rfind('.') {
        Some(dot) if dot > 0 => (&name[..dot], &name[dot..]),
        _ => (name, ""),
    };
    let mut path = dir.join(name);
    let mut n = 1;
    while path.exists() {
        path = dir.join(format!("{stem} ({n}){ext}"));
        n += 1;
    }
    path
}

pub struct Part {
    file: Option<File>,
    path: PathBuf,
    dir: PathBuf,
    name: String,
}

impl Part {
    /// `name` must already be safe to write (no folders).
    pub fn begin(dir: &Path, name: &str) -> io::Result<Part> {
        let mut n = 0;
        loop {
            let part = if n == 0 {
                dir.join(format!("{name}.part"))
            } else {
                dir.join(format!("{name}.{n}.part"))
            };
            match OpenOptions::new().write(true).create_new(true).open(&part) {
                Ok(file) => {
                    return Ok(Part {
                        file: Some(file),
                        path: part,
                        dir: dir.to_path_buf(),
                        name: name.to_string(),
                    })
                }
                Err(error) if error.kind() == io::ErrorKind::AlreadyExists => n += 1,
                Err(error) => return Err(error),
            }
        }
    }

    pub fn write(&mut self, data: &[u8]) -> io::Result<()> {
        match self.file.as_mut() {
            Some(file) => file.write_all(data),
            None => Err(io::Error::new(io::ErrorKind::Other, "the file is closed")),
        }
    }

    /// The whole file is there: give it its name. Returns where it is.
    pub fn finish(mut self) -> io::Result<PathBuf> {
        if let Some(mut file) = self.file.take() {
            file.flush()?;
        }
        let path = free_path(&self.dir, &self.name);
        std::fs::rename(&self.path, &path)?;
        self.path = PathBuf::new();
        Ok(path)
    }
}

impl Drop for Part {
    fn drop(&mut self) {
        self.file = None; // closed first: Windows removes no open file
        if !self.path.as_os_str().is_empty() {
            let _ = std::fs::remove_file(&self.path);
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn names(dir: &Path) -> Vec<String> {
        let mut found: Vec<String> = std::fs::read_dir(dir)
            .unwrap()
            .map(|entry| entry.unwrap().file_name().into_string().unwrap())
            .collect();
        found.sort();
        found
    }

    #[test]
    fn a_finished_download_has_its_name_and_no_part_left() {
        let dir = tempfile::tempdir().unwrap();
        let mut part = Part::begin(dir.path(), "film.mp4").unwrap();
        part.write(b"one ").unwrap();
        assert_eq!(names(dir.path()), ["film.mp4.part"]);
        part.write(b"two").unwrap();
        let path = part.finish().unwrap();
        assert_eq!(std::fs::read(path).unwrap(), b"one two");
        assert_eq!(names(dir.path()), ["film.mp4"]);
    }

    #[test]
    fn a_taken_name_is_not_written_over() {
        let dir = tempfile::tempdir().unwrap();
        std::fs::write(dir.path().join("a.txt"), "old").unwrap();
        let first = Part::begin(dir.path(), "a.txt").unwrap();
        let second = Part::begin(dir.path(), "a.txt").unwrap();
        assert_eq!(first.finish().unwrap(), dir.path().join("a (1).txt"));
        assert_eq!(second.finish().unwrap(), dir.path().join("a (2).txt"));
        assert_eq!(std::fs::read(dir.path().join("a.txt")).unwrap(), b"old");
    }

    #[test]
    fn a_download_given_up_leaves_nothing() {
        let dir = tempfile::tempdir().unwrap();
        let mut part = Part::begin(dir.path(), "big.bin").unwrap();
        part.write(b"half").unwrap();
        drop(part);
        assert!(names(dir.path()).is_empty());
    }
}
