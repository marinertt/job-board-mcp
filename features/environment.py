"""Keep component scenarios offline; live scenarios use explicit board configuration."""

from unittest.mock import patch


def before_scenario(context, scenario):
    if "component" in scenario.effective_tags:
        network = patch(
            "httpx.AsyncClient.send",
            side_effect=AssertionError("Component scenarios must not make network requests"),
        )
        network.start()
        context.add_cleanup(network.stop)


def before_feature(context, feature):
    if "browser" not in feature.tags:
        return
    import os
    import socket
    import subprocess
    import sys
    import tempfile
    import time
    from pathlib import Path
    from urllib.error import URLError
    from urllib.request import urlopen

    from playwright.sync_api import sync_playwright

    root = Path(__file__).resolve().parents[1]
    assert (root / "frontend/dist/index.html").is_file(), "Run npm --prefix frontend run build"
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]
    context.base_url = f"http://127.0.0.1:{port}"
    log = tempfile.TemporaryFile(mode="w+")
    context.add_cleanup(log.close)
    server = subprocess.Popen(
        [sys.executable, "-B", "-m", "features.support.browser_server", str(port)],
        cwd=root,
        env={**os.environ, "APP_ENV": "development", "APP_CHECK_REQUIRED": "false"},
        stdout=log,
        stderr=log,
    )

    def stop_server():
        if server.poll() is None:
            server.terminate()
            try:
                server.wait(timeout=5)
            except subprocess.TimeoutExpired:
                server.kill()
                server.wait(timeout=5)

    context.add_cleanup(stop_server)
    deadline = time.monotonic() + 15
    while time.monotonic() < deadline and server.poll() is None:
        try:
            with urlopen(context.base_url + "/api/health", timeout=1) as response:
                if response.status == 200:
                    break
        except (URLError, TimeoutError):
            time.sleep(0.05)
    else:
        log.seek(0)
        raise AssertionError(f"Browser test server failed to start: {log.read()}")
    playwright = sync_playwright().start()
    context.add_cleanup(playwright.stop)
    context.browser = playwright.chromium.launch()
    context.add_cleanup(context.browser.close)
