DEFAULT_NUM_SAMPLES = 1000
HOST = "127.0.0.1"
PORT = 8420

# Kept in sync with pyproject.toml's own `version` by hand at release time
# (see the release checklist) -- this is the one runtime-readable copy,
# used by the self-update check (backend/app/domain/updater.py). Not read
# from pyproject.toml directly since the frozen desktop .exe doesn't carry
# that file or a pip-installed package for importlib.metadata to find.
APP_VERSION = "1.2.2"
