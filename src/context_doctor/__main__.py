"""Allow running as ``python -m context_doctor``."""

from context_doctor.cli import main

if __name__ == "__main__":
    raise SystemExit(main())
