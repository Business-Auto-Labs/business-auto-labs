import logging

import uvicorn
from fastapi import Depends, FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from settings import settings
from configuration_api import router as configuration_router
from discovery_api import router as discovery_router
from email_discovery_api import router as email_discovery_router
from email_validation_api import router as email_validation_router
from lead_qualification_api import router as lead_qualification_router
from crm_api import router as crm_router
from campaign_api import router as campaign_router
from crm_api import _current_user


logger = logging.getLogger(__name__)

app = FastAPI(
    title="Business Automation Labs CRM API",
    description="Multi-niche, multi-country lead-generation CRM API",
    version="0.1.0",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=list(settings.frontend_origins),
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type"],
)


private_api = [Depends(_current_user)]
app.include_router(configuration_router, dependencies=private_api)
app.include_router(discovery_router, dependencies=private_api)
app.include_router(email_discovery_router, dependencies=private_api)
app.include_router(email_validation_router, dependencies=private_api)
app.include_router(lead_qualification_router, dependencies=private_api)
app.include_router(crm_router)
app.include_router(campaign_router)


@app.exception_handler(Exception)
async def unhandled_exception_handler(request: Request, exc: Exception) -> JSONResponse:
    logger.error(
        "Unhandled API error for %s %s",
        request.method,
        request.url.path,
        exc_info=(type(exc), exc, exc.__traceback__),
    )
    return JSONResponse(
        status_code=500,
        content={"detail": "Internal server error"},
    )


@app.get("/", tags=["root"])
async def root() -> dict[str, str]:
    return {"message": "Welcome to the Business Automation Labs CRM API"}


@app.get("/health", tags=["health"])
async def health_check() -> dict[str, str]:
    return {"status": "healthy", "service": "backend"}


if __name__ == "__main__":
    uvicorn.run(app, host=settings.api_host, port=settings.api_port)
