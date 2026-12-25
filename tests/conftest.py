"""Point the app at a throwaway data folder before anything imports it."""

import os
import tempfile

os.environ.update(APP_ENV="development", APP_API_KEYS="", CHAT_RATE_LIMIT="0",
                  DATA_DIR=tempfile.mkdtemp(prefix="maintenance-tests-"))
