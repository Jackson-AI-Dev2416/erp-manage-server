import logging

from fastapi import FastAPI
from starlette.middleware.cors import CORSMiddleware

from app.api.v1.router import api_router
from app.core.config import get_settings
from app.core.startup_checks import StartupConfigurationError, validate_production_settings

logger = logging.getLogger("ts3")

settings = get_settings()

app = FastAPI(title="TS-3 API", version="1.0.0-phase6")

if settings.app_env in ("verify", "development"):
    _cors_origins = [
        o.strip()
        for o in settings.chat_allowed_ws_origins.split(",")
        if o.strip().startswith("http")
    ]
    app.add_middleware(
        CORSMiddleware,
        allow_origins=_cors_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

app.include_router(api_router, prefix=settings.api_prefix)


@app.on_event("startup")
def _startup_validate() -> None:
    try:
        warnings = validate_production_settings(settings)
        for w in warnings:
            logger.warning("startup: %s", w)
    except StartupConfigurationError as exc:
        logger.error("startup configuration invalid: %s", exc)
        raise
