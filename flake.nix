{
  description = "Zero-Data: Python generation engine and Flutter Web/Linux workspace";

  inputs = {
    nixpkgs.url = "github:NixOS/nixpkgs/nixos-unstable";
  };

  outputs =
    { nixpkgs, ... }:
    let
      supportedSystems = [
        "x86_64-linux"
        "aarch64-linux"
        "aarch64-darwin"
      ];
      forAllSystems =
        f:
        nixpkgs.lib.genAttrs supportedSystems (
          system:
          f {
            pkgs = import nixpkgs { inherit system; };
          }
        );
    in
    {
      devShells = forAllSystems (
        { pkgs }:
        let
          python = pkgs.python3.withPackages (
            ps: with ps; [
              numpy
              scipy
              fastapi
              uvicorn
              pytest
              httpx
              orjson
              polars
              pymongo
            ]
          );
          backendPackages = [
            python
            pkgs.ruff
            pkgs.nixfmt
          ];
          linuxPackages = pkgs.lib.optionals pkgs.stdenv.hostPlatform.isLinux [
            pkgs.clang
            pkgs.cmake
            pkgs.ninja
            pkgs.pkg-config
            pkgs.gtk3
            pkgs.libsecret
            pkgs.libepoxy
            pkgs.libGL
            pkgs.libx11
          ];
        in
        {
          backend = pkgs.mkShell {
            packages = backendPackages;
            shellHook = ''
              export PYTHONDONTWRITEBYTECODE=1
              export PYTHONPATH="$(git rev-parse --show-toplevel)/src:''${PYTHONPATH:-}"
              export POLARS_MAX_THREADS=1
              export OPENBLAS_NUM_THREADS=1
            '';
          };
          default = pkgs.mkShell {
            packages = backendPackages ++ [ pkgs.flutter ] ++ linuxPackages;
            shellHook = ''
              export PYTHONDONTWRITEBYTECODE=1
              export PYTHONPATH="$(git rev-parse --show-toplevel)/src:''${PYTHONPATH:-}"
              export POLARS_MAX_THREADS=1
              export OPENBLAS_NUM_THREADS=1
              export LD_LIBRARY_PATH="${
                pkgs.lib.makeLibraryPath (linuxPackages ++ [ pkgs.stdenv.cc.cc.lib ])
              }:''${LD_LIBRARY_PATH:-}"
            '';
          };
        }
      );

      apps = forAllSystems (
        { pkgs }:
        let
          python = pkgs.python3.withPackages (
            ps: with ps; [
              numpy
              scipy
              fastapi
              uvicorn
              pytest
              httpx
              orjson
              polars
              pymongo
            ]
          );
          linuxLibs = pkgs.lib.optionals pkgs.stdenv.hostPlatform.isLinux [
            pkgs.gtk3
            pkgs.libsecret
            pkgs.libepoxy
            pkgs.libGL
            pkgs.libx11
            pkgs.stdenv.cc.cc.lib
          ];
          desktopRunner = pkgs.writeShellScriptBin "zero-data-desktop" ''
            set -euo pipefail
            ROOT="$(git rev-parse --show-toplevel 2>/dev/null || pwd)"
            BUNDLE="$ROOT/.cache/flutter-build/linux/x64/release/bundle/zero_data"
            if [ ! -x "$BUNDLE" ]; then
              echo "Building Zero-Data Linux desktop bundle..."
              nix develop "$ROOT" --command python "$ROOT/scripts/workspace.py" linux
            fi
            export ZDG_PYTHON="${python}/bin/python3"
            export ZDG_PYTHONPATH="$ROOT/src"
            export LD_LIBRARY_PATH="${pkgs.lib.makeLibraryPath linuxLibs}:''${LD_LIBRARY_PATH:-}"
            exec "$BUNDLE" "$@"
          '';
          webRunner = pkgs.writeShellScriptBin "zero-data-web" ''
            set -euo pipefail
            ROOT="$(git rev-parse --show-toplevel 2>/dev/null || pwd)"
            WEB_DIR="$ROOT/.cache/flutter-build/web"
            if [ ! -f "$WEB_DIR/index.html" ]; then
              echo "Building Zero-Data Web bundle..."
              nix develop "$ROOT" --command python "$ROOT/scripts/workspace.py" web
            fi
            export PYTHONDONTWRITEBYTECODE=1
            export PYTHONPATH="$ROOT/src:''${PYTHONPATH:-}"
            export POLARS_MAX_THREADS=1
            export OPENBLAS_NUM_THREADS=1
            export ZDG_WEB_DIR="$WEB_DIR"
            echo "Serving Zero-Data Web + API on http://127.0.0.1:''${ZDG_PORT:-8000}"
            exec "${python}/bin/python3" -m zero_data.server
          '';
        in
        {
          desktop = {
            type = "app";
            program = "${desktopRunner}/bin/zero-data-desktop";
          };
          web = {
            type = "app";
            program = "${webRunner}/bin/zero-data-web";
          };
        }
      );
    };
}
