"""BirdNET-Pi's own addresses, for whatever still calls them once Wrennie answers where BirdNET-Pi
did: its ``/api/v1`` is gone, and says where to look instead. (Its pages, recordings and live
stream are answered with the web app: ``wrennie.api.app``.)"""

from __future__ import annotations

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from ...oldapp import named

router = APIRouter()

V1_GONE = (
    "This is Wrennie: BirdNET-Pi’s /api/v1 isn’t here. Wrennie’s own API is /api/v2 (its pages "
    "are at /api/docs), and a script or Home Assistant calls it with a token made in Settings → People "
    "& sharing."
)


@router.api_route(
    "/api/v1/{rest:path}", methods=["GET", "POST", "PUT", "PATCH", "DELETE"], include_in_schema=False
)
def birdnet_pi_api(rest: str, request: Request) -> JSONResponse:
    said = named(V1_GONE, request.app.state.wrennie.beside.name)
    return JSONResponse({"detail": said, "docs": "/api/docs"}, status_code=410)
