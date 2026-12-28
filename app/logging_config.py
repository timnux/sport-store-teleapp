"""Central logging configuration (stdlib logging, no third-party dependency).

Production code logs through module loggers instead of ``print()`` so Railway
captures levels, timestamps and logger names consistently. Set ``LOG_LEVEL``
(e.g. ``DEBUG``, ``WARNING``) to adjust verbosity.
"""
import logging
import os
import sys

LOG_FORMAT = "%(asctime)s %(levelname)s %(name)s %(message)s"


def configure_logging(level=None):
    """Configure the root logger once without duplicating handlers."""
    level_name = str(level or os.environ.get("LOG_LEVEL", "INFO")).strip().upper()
    log_level = getattr(logging, level_name, logging.INFO)
    root = logging.getLogger()
    if not root.handlers:
        handler = logging.StreamHandler(sys.stdout)
        handler.setFormatter(logging.Formatter(LOG_FORMAT))
        root.addHandler(handler)
    root.setLevel(log_level)
