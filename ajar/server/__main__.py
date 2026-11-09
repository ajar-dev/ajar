"""Start the server: `python -m ajar.server`.

PORT (default 8000) and HOST (default 127.0.0.1) come from the environment. The GitHub token
comes from AJAR_GITHUB_TOKEN, or, when that is not set, from the same name in
~/.config/genhacks/env (local runs). Behind a reverse proxy, set AJAR_TRUSTED_PROXIES to the
proxy's address so the per-IP limit sees the client address instead of the proxy's.
"""
from __future__ import annotations

import logging
import os

import uvicorn

from .app import create_app, server_token


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    port = int(os.environ.get("PORT", "8000"))
    host = os.environ.get("HOST", "127.0.0.1")
    proxies = os.environ.get("AJAR_TRUSTED_PROXIES", "").strip()
    token = server_token()
    if not token:
        logging.getLogger("ajar.server").warning(
            "AJAR_GITHUB_TOKEN is not set (environment or ~/.config/genhacks/env): /api/check will answer 503")
    uvicorn.run(create_app(token=token), host=host, port=port, proxy_headers=bool(proxies),
                forwarded_allow_ips=proxies or None, server_header=False, log_level="info")


if __name__ == "__main__":
    main()
