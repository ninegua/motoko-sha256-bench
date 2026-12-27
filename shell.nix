{
  pkgs ? import <nixpkgs> { },
}:
with pkgs;
let
  ic-nix-src = builtins.fetchGit {
    url = "https://github.com/ninegua/ic-nix";
  };
  ic-nix = import ic-nix-src { inherit pkgs; };

  motoko-src = fetchgit {
    url = "https://github.com/ninegua/motoko";
    rev = "37f35e64913eb81f9228fcfc8e2957379bd40495";
    sha256 = "sha256-akCtr6c4nZq6E8DYf04YudCkI4TjtVr1oY+w9MRPix0=";
  };

  pkgs-with-overlay = pkgs.appendOverlays ([
    (import (builtins.fetchTarball
      "https://github.com/oxalica/rust-overlay/archive/master.tar.gz"))
    (self: super: {
      rust-nightly = self.rust-bin.nightly."2026-07-25".default.override {
        targets = [ "wasm32-wasip1" ];
        extensions = [ "rust-src" ];
      };
    })
  ]);

  ic-nix-sources = import "${ic-nix-src}/nix/sources.nix" {
    fetchgit = pkgs.fetchgit;
  };

  motoko = import "${ic-nix-src}/motoko.nix" {
    pkgs = pkgs-with-overlay;
    sources = ic-nix-sources // {
      motoko = motoko-src;
    };
  };

  xclip = writeShellScriptBin "xclip" ''
    exec ${wl-clipboard}/bin/wl-copy "$@"
  '';
in
pkgs.mkShell {
  buildInputs = [
    motoko.moc
    ic-nix.vessel
    wasmtime
    binaryen
    lld
    cargo
    rustc
    clippy
    python3
  ];
}
