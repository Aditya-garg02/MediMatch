"""Start the restart-safe free portfolio service. Only public information is served."""

import base64
import os
from pathlib import Path
import secrets
import signal
import subprocess
import sys
import time


def main() -> int:
    env = os.environ.copy()
    env.update(MM_PUBLIC_DEMO="true", MM_SYNTHETIC_ONLY="true", MEDIMATCH_PUBLIC_DEMO="true",
               MEDIMATCH_SYNTHETIC_ONLY="true", MM_SIGNING_KEY=secrets.token_urlsafe(48),
               MM_ENCRYPTION_KEY=base64.urlsafe_b64encode(secrets.token_bytes(32)).decode(),
               MM_ORIGIN=env.get("RENDER_EXTERNAL_URL", "http://localhost:10000"),
               HOSTNAME="0.0.0.0", PORT=env.get("PORT", "10000"), NODE_OPTIONS="--max-old-space-size=128")
    children: list[subprocess.Popen] = []
    stopping = False

    def stop(_signal, _frame):
        nonlocal stopping
        stopping = True

    for signum in (signal.SIGTERM, signal.SIGINT):
        signal.signal(signum, stop)

    def launch(command: list[str], cwd: Path | None = None):
        process = subprocess.Popen(command, env=env, cwd=cwd)
        children.append(process)
        return process

    try:
        database = launch(["postgres", "-D", env["PGDATA"]])
        for _ in range(60):
            if stopping or database.poll() is not None:
                return 1
            probe = subprocess.run(["pg_isready", "-q", "-h", "/tmp", "-d", "medimatch"], check=False)
            if probe.returncode == 0:
                break
            time.sleep(1)
        else:
            return 1
        launch([sys.executable, "-m", "uvicorn", "medimatch.main:app", "--host", "127.0.0.1", "--port", "8000", "--no-access-log"])
        launch(["node", "server.js"], Path("/app/web"))
        while not stopping:
            if any(child.poll() is not None for child in children):
                return 1
            time.sleep(1)
        return 0
    finally:
        for child in reversed(children):
            if child.poll() is None:
                child.terminate()
        for child in reversed(children):
            try:
                child.wait(timeout=8)
            except subprocess.TimeoutExpired:
                child.kill()
                child.wait()


if __name__ == "__main__":
    raise SystemExit(main())
