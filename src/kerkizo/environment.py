"""Runtime options shared with pre-rename installations."""

import os


def full_verify():
    # A strict check requested under either name must not be weakened.
    return bool(os.getenv("KERKIZO_FULL_VERIFY") or os.getenv("SUBWORK_FULL_VERIFY"))
