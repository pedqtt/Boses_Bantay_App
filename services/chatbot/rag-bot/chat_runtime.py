"""Private error/timing logs. Nothing propagates to a public UI or console."""
import logging
from logging.handlers import RotatingFileHandler
import re

import config


class RedactingFormatter(logging.Formatter):
    def format(self, record):
        value = super().format(record)
        if config.SUPABASE_SERVICE_ROLE_KEY:
            value = value.replace(config.SUPABASE_SERVICE_ROLE_KEY, '[REDACTED]')
        return value


def runtime_logger():
    logger = logging.getLogger('barangay_chat_runtime')
    if not logger.handlers:
        try:
            folder = config.ROOT / '.private'
            folder.mkdir(exist_ok=True)
            handler = RotatingFileHandler(folder / 'chat-runtime.log', maxBytes=1_000_000, backupCount=2, encoding='utf-8')
            handler.setFormatter(RedactingFormatter('%(asctime)s %(levelname)s %(message)s'))
        except OSError:
            handler = logging.NullHandler()
        logger.addHandler(handler)
        logger.setLevel(logging.INFO)
        logger.propagate = False
    return logger
