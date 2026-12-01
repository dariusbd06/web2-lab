"""Public cached SVG badges (C-006)."""
from fastapi import APIRouter, Depends, Header, Response
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.services.badges import BADGE_TTL_SECONDS, badge_etag, get_badge_svg, not_found_badge

router = APIRouter()

SVG = "image/svg+xml"


@router.get("/{owner}/{repo}/{badge_type}.svg", summary="Cached SVG badge (C-006)")
def get_badge(
    owner: str,
    repo: str,
    badge_type: str,
    if_none_match: str | None = Header(None, alias="If-None-Match"),
    db: Session = Depends(get_db),
) -> Response:
    svg = get_badge_svg(db, f"{owner}/{repo}", badge_type)
    if svg is None:
        return Response(content=not_found_badge(), status_code=404, media_type=SVG,
                        headers={"Cache-Control": "no-cache"})

    etag = badge_etag(svg)
    headers = {"Cache-Control": f"public, max-age={BADGE_TTL_SECONDS}", "ETag": etag}
    if if_none_match == etag:
        return Response(status_code=304, headers=headers)
    return Response(content=svg, media_type=SVG, headers=headers)
