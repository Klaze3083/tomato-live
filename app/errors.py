from fastapi import HTTPException
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from psycopg import OperationalError
from psycopg_pool import PoolTimeout, TooManyRequests
from starlette.exceptions import HTTPException as StarletteHTTPException


def fail(status, code, message):
    raise HTTPException(status, {"code": code, "message": message})


async def http_error(request, exc):
    detail = (
        exc.detail
        if isinstance(exc.detail, dict)
        else {"code": "HTTP_ERROR", "message": exc.detail}
    )
    return JSONResponse({"error": detail}, exc.status_code, headers=exc.headers)


async def invalid(request, exc):
    error = exc.errors()[0]
    field = ".".join(map(str, error["loc"]))
    return JSONResponse(
        {"error": {"code": "INVALID_INPUT", "message": f"{field}: {error['msg']}"}}, 422
    )


async def unavailable(request, exc):
    return JSONResponse(
        {"error": {"code": "UNAVAILABLE", "message": "Service temporarily unavailable."}}, 503
    )


def install(app):
    app.add_exception_handler(StarletteHTTPException, http_error)
    app.add_exception_handler(RequestValidationError, invalid)
    for error in (OperationalError, PoolTimeout, TooManyRequests):
        app.add_exception_handler(error, unavailable)
