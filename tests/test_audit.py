import logging

from app.services.audit import AUDIT_HANDLER_KEY, close_audit_logger


def test_audit_file_handler_can_be_closed_explicitly(app):
    handler = app.extensions[AUDIT_HANDLER_KEY]
    logger = logging.getLogger("sigoc.audit")

    assert handler in logger.handlers
    assert handler.stream is not None

    close_audit_logger(app)

    assert handler not in logger.handlers
    assert handler.stream is None
