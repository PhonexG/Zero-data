{
  description = "Zero-Data: Synthetic Data Generator development environment";

  inputs = {
    nixpkgs.url = "github:NixOS/nixpkgs/nixos-unstable";
  };

  outputs = { self, nixpkgs }:
    let
      supportedSystems = [
        "x86_64-linux"
        "aarch64-linux"
        "x86_64-darwin"
        "aarch64-darwin"
      ];
      forAllSystems = f: nixpkgs.lib.genAttrs supportedSystems (system: f {
        pkgs = import nixpkgs {
          inherit system;
          config.allowUnfree = true;
        };
      });
    in
    {
      devShells = forAllSystems ({ pkgs }: {
        default = pkgs.mkShell {
          packages = [
            # Python with core mathematical & backend dependencies
            (pkgs.python3.withPackages (ps: with ps; [
              # Core Math & Data Generation
              numpy
              pandas
              scipy

              # Distributed Tasks & Caching
              celery
              redis

              # Database Drivers & ORM
              psycopg2
              pymongo
              sqlalchemy

              # Backend Web Framework (Django 5)
              django_5
              djangorestframework
              django-cors-headers

              # Development utilities
              pip
              virtualenv
              ipython
            ]))

            # Node.js runtime & npm for UI frontend
            pkgs.nodejs

            # Database & Service CLI tools
            pkgs.postgresql
            pkgs.redis
            pkgs.mongosh

            # Container & orchestration
            pkgs.docker-compose
          ];

          shellHook = ''
            # Dynamic linker path for C libraries
            export LD_LIBRARY_PATH="${pkgs.lib.makeLibraryPath [
              pkgs.stdenv.cc.cc.lib
              pkgs.zlib
              pkgs.libpq
            ]}:''${LD_LIBRARY_PATH:-}"

            # Make root and core modules importable
            export PYTHONPATH="$PWD:$PWD/core:''${PYTHONPATH:-}"

            echo "=========================================================="
            echo "Zero-Data Dev Environment (Nix Flake)"
            echo "=========================================================="
            echo " - Python: $(python --version)"
            echo " - Node:   $(node --version) / npm $(npm --version)"
            echo ""
            echo " Quick Start Commands:"
            echo "   - Start API:       python manage.py runserver 0.0.0.0:8000"
            echo "   - Start Celery:    celery -A api worker --loglevel=info"
            echo "   - Start CeleryBeat celery -A api beat --loglevel=info"
            echo "   - Start UI:        cd ui && npm install && npm run dev"
            echo "   - Docker Compose:  docker compose up"
            echo "=========================================================="
          '';
        };
      });
    };
}
