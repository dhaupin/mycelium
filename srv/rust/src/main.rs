use std::path::PathBuf;
use std::sync::Arc;

use mycelium_rust_srv::{bind, serve, SrvState};

fn main() {
    let token = std::env::var("MYCELIUM_SRV_TOKEN").unwrap_or_default();
    let host = std::env::var("MYCELIUM_SRV_HOST").unwrap_or_else(|_| "127.0.0.1".to_string());
    let port = std::env::var("MYCELIUM_SRV_PORT")
        .ok()
        .and_then(|value| value.parse().ok())
        .unwrap_or(8767u16);
    let root =
        PathBuf::from(std::env::var("MYCELIUM_SRV_DATA").unwrap_or_else(|_| ".".to_string()));
    std::fs::create_dir_all(&root).expect("data root");
    let state = Arc::new(SrvState::new(root, token));
    let (listener, addr) = bind(&format!("{host}:{port}")).expect("bind");
    println!("mycelium rust srv listening on http://{addr}");
    serve(listener, state);
}
