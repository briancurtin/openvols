import contextlib
import typing

import fastapi
import fastapi.responses
from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor

from openvols import data, notifications, telemetry
from openvols.api import auth


@contextlib.asynccontextmanager
async def lifespan(app: fastapi.FastAPI) -> typing.AsyncGenerator[None]:
    async with (
        data.create_store(data.DataSettings()) as store,
        notifications.email.create_email_sender(
            notifications.email.EmailSettings()
        ) as email_sender,
    ):
        app.state.store = store
        app.state.email_sender = email_sender

        if email := auth.settings().bootstrap_admin_email:
            await data.bootstrap_super_admin(store, email)

        yield


app = fastapi.FastAPI(title="OpenVols API", lifespan=lifespan)
FastAPIInstrumentor.instrument_app(
    app, tracer_provider=telemetry.tracer_provider, meter_provider=telemetry.meter_provider
)


@app.exception_handler(data.NotFoundError)
async def handle_not_found(
    request: fastapi.Request, exc: data.NotFoundError
) -> fastapi.responses.JSONResponse:
    return fastapi.responses.JSONResponse(status_code=404, content={"detail": str(exc)})


@app.exception_handler(data.ConflictError)
async def handle_conflict(
    request: fastapi.Request, exc: data.ConflictError
) -> fastapi.responses.JSONResponse:
    return fastapi.responses.JSONResponse(status_code=409, content={"detail": str(exc)})


@app.exception_handler(data.InvalidExpirationError)
async def handle_invalid_expiration(
    request: fastapi.Request, exc: data.InvalidExpirationError
) -> fastapi.responses.JSONResponse:
    return fastapi.responses.JSONResponse(status_code=422, content={"detail": str(exc)})


@app.exception_handler(data.InsufficientRoleError)
async def handle_insufficient_role(
    request: fastapi.Request, exc: data.InsufficientRoleError
) -> fastapi.responses.JSONResponse:
    return fastapi.responses.JSONResponse(status_code=403, content={"detail": str(exc)})


import openvols.api.routers  # noqa: E402,F401  (registers routes on `app`)
