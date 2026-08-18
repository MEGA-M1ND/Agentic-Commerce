from __future__ import annotations

import threading
import time

import uvicorn

from app.seller_mock.server import create_app


class ServerHandle:
    def __init__(self, host: str, port: int, include_adversarial: bool = False):
        self.app = create_app(include_adversarial=include_adversarial)
        config = uvicorn.Config(self.app, host=host, port=port, log_level="warning")
        self.server = uvicorn.Server(config)
        self.thread = threading.Thread(target=self.server.run, daemon=True)
        self.base_url = f"http://{host}:{port}"

    def start(self, timeout: float = 5.0) -> None:
        self.thread.start()
        deadline = time.time() + timeout
        while time.time() < deadline:
            if self.server.started:
                return
            time.sleep(0.05)
        raise RuntimeError("mock seller failed to start within timeout")

    def stop(self, timeout: float = 5.0) -> None:
        self.server.should_exit = True
        self.thread.join(timeout=timeout)
