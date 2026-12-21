"""FastAPI gateway: authenticated, streaming chat over a provider-neutral inference interface."""

from __future__ import annotations

import json
import logging
from collections.abc import AsyncIterator
from contextlib import aclosing, asynccontextmanager
from pathlib import Path

from fastapi import Depends, FastAPI, Header, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from .. import __version__
from ..config import Settings
from ..inference import (
    ChatMessage,
    GenerationOptions,
    InferenceError,
    InferenceProvider,
    ModelNotFoundError,
    OllamaProvider,
    ProviderTimeoutError,
    ProviderUnavailableError,
    Usage,
)
from .guards import ApiError, GenerationGate, RateLimiter, RequestContextMiddleware, check_bearer
from .schemas import ChatRequest, ChatResponse, Message, ModelOut, ModelsResponse, UsageOut

log = logging.getLogger("laop.api")
STATIC_DIR = Path(__file__).parent / "static"

_PROVIDER_STATUS = {
    ModelNotFoundError: 404,
    ProviderUnavailableError: 503,
    ProviderTimeoutError: 504,
}


def _usage_out(u: Usage) -> UsageOut:
    return UsageOut(
        prompt_tokens=u.prompt_tokens,
        completion_tokens=u.completion_tokens,
        load_s=round(u.load_s, 3),
        prompt_s=round(u.prompt_s, 3),
        generation_s=round(u.generation_s, 3),
        total_s=round(u.total_s, 3),
        generation_tok_per_s=round(u.generation_tok_per_s, 1),
    )


def _api_error_from(e: InferenceError) -> ApiError:
    return ApiError(_PROVIDER_STATUS.get(type(e), 502), e.code, str(e))


def _sse(event: str, data: dict) -> bytes:
    return f"event: {event}\ndata: {json.dumps(data, separators=(',', ':'))}\n\n".encode()


def _request_id(request: Request) -> str:
    return request.scope.get("state", {}).get("request_id", "")


def create_app(settings: Settings, provider: InferenceProvider | None = None) -> FastAPI:
    settings.check_startup()
    provider = provider or OllamaProvider(settings.ollama_url, timeout_s=settings.request_timeout_s)
    token = settings.api_token.get_secret_value()
    limiter = RateLimiter(settings.rate_limit_per_minute)
    gate = GenerationGate(settings.max_concurrent_generations, settings.max_queued_generations)

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        yield
        await provider.aclose()

    app = FastAPI(
        title="LAOP",
        version=__version__,
        lifespan=lifespan,
        docs_url=None,  # no unauthenticated API browser
        redoc_url=None,
        openapi_url=None,
    )
    app.add_middleware(RequestContextMiddleware, max_body_bytes=settings.max_request_bytes)

    # ---- errors -------------------------------------------------------------------

    def _error(request: Request, status: int, code: str, message: str, headers=None) -> JSONResponse:
        body = {"error": {"code": code, "message": message, "request_id": _request_id(request)}}
        return JSONResponse(body, status_code=status, headers=headers)

    @app.exception_handler(ApiError)
    async def _api_error(request: Request, e: ApiError):
        return _error(request, e.status, e.code, e.message, e.headers)

    @app.exception_handler(InferenceError)
    async def _inference_error(request: Request, e: InferenceError):
        err = _api_error_from(e)
        return _error(request, err.status, err.code, err.message)

    @app.exception_handler(RequestValidationError)
    async def _validation_error(request: Request, e: RequestValidationError):
        # Report field locations only; never echo submitted values (they may be prompts).
        fields = sorted({".".join(str(p) for p in err["loc"][1:]) or "body" for err in e.errors()})
        return _error(request, 422, "invalid_request", f"invalid fields: {', '.join(fields)}")

    @app.exception_handler(StarletteHTTPException)
    async def _http_error(request: Request, e: StarletteHTTPException):
        code = {404: "not_found", 405: "method_not_allowed"}.get(e.status_code, "http_error")
        return _error(request, e.status_code, code, str(e.detail))

    @app.exception_handler(Exception)
    async def _unhandled(request: Request, e: Exception):
        log.exception("unhandled error request_id=%s", _request_id(request))
        return _error(request, 500, "internal_error", "internal server error")

    # ---- dependencies ---------------------------------------------------------------

    async def guard(authorization: str | None = Header(default=None)) -> None:
        limiter.check()
        check_bearer(authorization, token)

    # ---- public endpoints --------------------------------------------------------------

    @app.get("/health")
    async def health():
        return {"status": "ok", "version": __version__}

    @app.get("/ready")
    async def ready():
        h = await provider.health()
        model_ok = False
        if h.ok:
            try:
                await provider.capabilities(settings.default_model)
                model_ok = True
            except InferenceError:
                pass
        ok = h.ok and model_ok
        body = {
            "status": "ready" if ok else "not_ready",
            "checks": {"provider": h.ok, "default_model": model_ok},
        }
        return JSONResponse(body, status_code=200 if ok else 503)

    @app.get("/", include_in_schema=False)
    async def index():
        return FileResponse(STATIC_DIR / "index.html", headers=_CSP)

    @app.get("/app.js", include_in_schema=False)
    async def app_js():
        return FileResponse(STATIC_DIR / "app.js", media_type="text/javascript")

    # ---- authenticated v1 ------------------------------------------------------------------

    @app.get("/v1/models", dependencies=[Depends(guard)])
    async def models() -> ModelsResponse:
        items = await provider.list_models()
        return ModelsResponse(
            default=settings.default_model,
            models=[
                ModelOut(
                    id=m.id,
                    family=m.family,
                    parameter_size=m.parameter_size,
                    quantization=m.quantization,
                    context_length=m.context_length,
                    size_bytes=m.size_bytes,
                    capabilities=list(m.capabilities),
                )
                for m in items
            ],
        )

    @app.post("/v1/chat", dependencies=[Depends(guard)])
    async def chat(req: ChatRequest, request: Request):
        model = req.model or settings.default_model
        max_tokens = req.max_tokens or settings.default_max_tokens
        if max_tokens > settings.max_tokens_cap:
            raise ApiError(422, "invalid_request", f"max_tokens exceeds cap of {settings.max_tokens_cap}")
        messages = [ChatMessage(role=m.role, content=m.content) for m in req.messages]
        options = GenerationOptions(
            max_tokens=max_tokens,
            temperature=req.temperature,
            num_ctx=req.num_ctx or settings.default_num_ctx,
            seed=req.seed,
            think=settings.think,
        )
        request_id = _request_id(request)

        if not req.stream:
            await gate.acquire(settings.request_timeout_s)
            try:
                result = await provider.generate(model, messages, options)
            finally:
                gate.release()
            return ChatResponse(
                request_id=request_id,
                model=model,
                message=Message(role="assistant", content=result.text or " "),
                finish_reason=result.finish_reason,
                usage=_usage_out(result.usage),
            )

        # Reject immediately (HTTP 429) if the queue is full. The slot itself is acquired
        # inside the generator so it is always released, even if the client disconnects
        # before streaming begins.
        gate.check_capacity()

        async def events() -> AsyncIterator[bytes]:
            yield _sse("start", {"request_id": request_id, "model": model})
            try:
                await gate.acquire(settings.request_timeout_s)
            except ApiError as e:
                yield _sse("error", {"code": e.code, "message": e.message, "request_id": request_id})
                return
            completed = False
            try:
                async with aclosing(provider.stream(model, messages, options)) as stream:
                    async for chunk in stream:
                        if chunk.text:
                            yield _sse("token", {"text": chunk.text})
                        if chunk.done:
                            completed = True
                            usage = _usage_out(chunk.usage or Usage()).model_dump()
                            yield _sse("done", {"finish_reason": chunk.finish_reason, "usage": usage})
            except InferenceError as e:
                err = _api_error_from(e)
                yield _sse("error", {"code": err.code, "message": err.message, "request_id": request_id})
            finally:
                gate.release()
                if not completed:
                    log.info("stream ended without completion request_id=%s", request_id)

        return StreamingResponse(
            events(), media_type="text/event-stream", headers={"X-Accel-Buffering": "no"}
        )

    return app


_CSP = {
    "Content-Security-Policy": (
        "default-src 'none'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
        "connect-src 'self'; img-src 'self' data:; base-uri 'none'; form-action 'none'; "
        "frame-ancestors 'none'"
    )
}
