"""Ejecutor Waitress con apagado controlado para la tarea de Windows de SIGOC."""

from __future__ import annotations

import argparse
import os
from pathlib import Path
import sys
import threading
import time


PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))
os.chdir(PROJECT_ROOT)

from waitress import create_server  # noqa: E402
from wsgi import app  # noqa: E402


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Ejecuta SIGOC con Waitress")
    parser.add_argument("--host", default="0.0.0.0")
    parser.add_argument("--port", type=int, default=8009)
    parser.add_argument("--threads", type=int, default=8)
    parser.add_argument("--stop-file", type=Path, required=True)
    return parser.parse_args()


def close_oracle_pools() -> None:
    pools = app.extensions.get("oracle_pools")
    if pools is not None:
        pools.close()


def main() -> int:
    args = parse_args()
    server = create_server(
        app,
        host=args.host,
        port=args.port,
        threads=args.threads,
    )
    shutdown_requested = threading.Event()

    def watch_stop_file() -> None:
        while not shutdown_requested.wait(1.0):
            if args.stop_file.is_file():
                print("Solicitud de detencion recibida; cerrando Waitress.", flush=True)
                server.close()
                return

    watcher = threading.Thread(
        target=watch_stop_file,
        name="sigoc-stop-watcher",
        daemon=True,
    )
    watcher.start()

    print(
        f"SIGOC escuchando en http://{args.host}:{args.port} con {args.threads} hilos.",
        flush=True,
    )
    try:
        server.run()
        return 0
    except KeyboardInterrupt:
        print("Interrupcion recibida; cerrando Waitress.", flush=True)
        return 0
    finally:
        shutdown_requested.set()
        try:
            server.close()
        finally:
            dispatcher = getattr(server, "task_dispatcher", None)
            if dispatcher is not None:
                dispatcher.shutdown()
            close_oracle_pools()
        watcher.join(timeout=2.0)
        time.sleep(0.1)
        print("Waitress y pools Oracle cerrados.", flush=True)


if __name__ == "__main__":
    raise SystemExit(main())
