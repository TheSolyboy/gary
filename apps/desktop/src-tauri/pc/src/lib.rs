//! Gary on this PC: he asks for a command or a file, and this crate decides, with rules that are
//! kept here and nowhere else (docs/design/pc.md).
//!
//! `client` keeps a connection out to `gary serve` and answers its calls, `rules` says for each
//! one whether it runs, is asked about or is refused, and `run` and `files` do the work. It knows
//! nothing about windows: the app shows the questions and hands back the answers.

pub mod auto;
pub mod client;
pub mod command;
pub mod computer;
pub mod files;
pub mod paths;
pub mod rules;
pub mod run;

/// What a call came to: the text Gary gets, and whether it is an error.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Outcome {
    pub text: String,
    pub failed: bool,
}

impl Outcome {
    pub fn ok(text: impl Into<String>) -> Self {
        Self { text: text.into(), failed: false }
    }

    pub fn error(text: impl Into<String>) -> Self {
        Self { text: text.into(), failed: true }
    }
}
