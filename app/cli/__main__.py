import sys

from app.cli.bootstrap_super_admin import main as bootstrap_main

if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "bootstrap-super-admin":
        raise SystemExit(bootstrap_main())
    print("Usage: python -m app.cli bootstrap-super-admin", file=sys.stderr)
    raise SystemExit(1)
