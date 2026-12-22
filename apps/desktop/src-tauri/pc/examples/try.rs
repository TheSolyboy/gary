//! A PC without a window, for `tests/test_pc_app.py`: the real client against the real
//! `gary serve`. Arguments: Gary's address, his token, a folder to keep things in, the home
//! folder. It prints the code, then says yes to every question whose command or path holds
//! "please" and no to the others.

use gary_pc::client::{Link, Pc, Tell};
use gary_pc::rules::{Folder, Rules};
use std::path::PathBuf;
use std::time::Duration;

#[tokio::main(flavor = "current_thread")]
async fn main() {
    let args: Vec<String> = std::env::args().skip(1).collect();
    let [server, token, own, home] = &args[..] else { panic!("server token own home") };
    let home = PathBuf::from(home);
    let (told, mut asking) = tokio::sync::mpsc::unbounded_channel();
    let pc = Pc::new(PathBuf::from(own), vec![], home.clone(), tokio::runtime::Handle::current(), move |tell| {
        if tell == Tell::Asking {
            let _ = told.send(());
        }
    })
    .unwrap();
    let rules = Rules {
        folders: vec![Folder { path: home.join("code"), write: true }],
        commands: vec!["echo *".into()],
        remote_answers: false,
    };
    pc.set_rules(rules).unwrap();
    pc.pair(server, token, "try").await.unwrap();
    let Link::Pairing { code } = pc.view().link else { panic!("no code") };
    println!("{code}");
    while let Some(()) = asking.recv().await {
        tokio::time::sleep(Duration::from_millis(100)).await;
        for question in pc.view().questions {
            let _ = pc.answer(&question.id, question.what.contains("please"), false);
        }
    }
}
