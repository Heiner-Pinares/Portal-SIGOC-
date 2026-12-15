import json
import logging
from pathlib import Path

from flask import current_app

from app.db import get_db


AUDIT_HANDLER_KEY = "sigoc_audit_file_handler"


def configure_audit_logger(app):
    path = Path(app.config["AUDIT_LOG_PATH"])
    path.parent.mkdir(parents=True, exist_ok=True)
    logger = logging.getLogger("sigoc.audit")
    logger.setLevel(logging.INFO)

    # create_app() se ejecuta varias veces en las pruebas. En Windows un
    # FileHandler anterior mantiene bloqueado el archivo temporal, por lo que
    # retiramos solamente los handlers creados por SIGOC, sin tocar caplog u
    # otros handlers instalados por el servidor.
    for existing in list(logger.handlers):
        if getattr(existing, "_sigoc_audit_handler", False):
            logger.removeHandler(existing)
            existing.close()

    handler = logging.FileHandler(path, encoding="utf-8")
    handler._sigoc_audit_handler = True
    handler.setFormatter(logging.Formatter("%(asctime)s %(message)s"))
    logger.addHandler(handler)
    app.extensions[AUDIT_HANDLER_KEY] = handler


def close_audit_logger(app):
    """Cierra el archivo de auditoría asociado a una instancia de Flask."""
    handler = app.extensions.pop(AUDIT_HANDLER_KEY, None)
    if handler is None:
        return

    logger = logging.getLogger("sigoc.audit")
    if handler in logger.handlers:
        logger.removeHandler(handler)
    handler.flush()
    handler.close()


def audit(operation, result, correlation_id, user=None, campaign=None, record_key=None, details=None):
    safe_details = details or {}
    db = get_db()
    db.execute(
        """INSERT INTO audit_events
           (correlation_id, user_id, username, operation, campaign, record_key, result, details)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
        (
            correlation_id, user.get("id") if user else None, user.get("username") if user else None,
            operation, campaign, record_key, result, json.dumps(safe_details, ensure_ascii=False),
        ),
    )
    db.commit()
    logging.getLogger("sigoc.audit").info(json.dumps({
        "correlation_id": correlation_id, "username": user.get("username") if user else None,
        "operation": operation, "campaign": campaign, "record_key": record_key,
        "result": result, "details": safe_details,
    }, ensure_ascii=False))

