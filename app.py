"""Fallback entry point for platforms that run `uvicorn app:app` (Deployxa's FastAPI preset).

The main path is the Dockerfile (`python -m ajar.server`). This builds the same app the same way:
token from AJAR_GITHUB_TOKEN (or ~/.config/genhacks/env locally), limits from AJAR_PER_IP_LIMIT,
AJAR_HOURLY_LIMIT and AJAR_DAILY_LIMIT, same cache. HOST, PORT and AJAR_TRUSTED_PROXIES are not
read here: uvicorn's own flags decide them. Behind a proxy, the equivalent of AJAR_TRUSTED_PROXIES is uvicorn's
FORWARDED_ALLOW_IPS variable (the proxy's address or range; never "*"). See docs/deploy.md.
"""
import logging

from ajar.server.app import create_app_from_env

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
app = create_app_from_env()
