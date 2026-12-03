"""Badge SVG generation and Redis cache (C-006)."""
import hashlib
from html import escape
from typing import Optional, Tuple

from sqlalchemy.orm import Session

from app.models.analysis import AnalysisJob
from app.models.repository import Repository
from app.worker.redis import get_redis_client

BADGE_TYPES = ("quality", "tests", "vulnerabilities", "last-scan")
BADGE_TTL_SECONDS = 300

# DESIGN.md status tokens (light values: a badge is an image on any background)
COLOR_SUCCESS = "#16a34a"
COLOR_WARNING = "#ca8a04"
COLOR_DANGER = "#dc2626"
COLOR_MUTED = "#64748b"
COLOR_LABEL = "#0f172a"


def badge_cache_key(full_name: str, badge_type: str) -> str:
    return f"badge:{full_name}:{badge_type}"


def badge_etag(svg: str) -> str:
    return '"' + hashlib.sha256(svg.encode("utf-8")).hexdigest()[:16] + '"'


def invalidate_repo_badges(full_name: str) -> None:
    """Drop every cached badge of a repository (called when an analysis completes)."""
    get_redis_client().delete(*(badge_cache_key(full_name, t) for t in BADGE_TYPES))


def _text_width(text: str) -> int:
    # Approximation of Verdana 11px glyph widths, as shields.io-style badges use
    return int(len(text) * 6.5) + 10


def render_badge_svg(label: str, value: str, color: str) -> str:
    """Flat two-part badge: dark label on the left, colored value on the right."""
    lw, vw = _text_width(label), _text_width(value)
    width = lw + vw
    lbl, val = escape(label), escape(value)
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="20" role="img" '
        f'aria-label="{lbl}: {val}"><title>{lbl}: {val}</title>'
        f'<clipPath id="r"><rect width="{width}" height="20" rx="3" fill="#fff"/></clipPath>'
        f'<g clip-path="url(#r)"><rect width="{lw}" height="20" fill="{COLOR_LABEL}"/>'
        f'<rect x="{lw}" width="{vw}" height="20" fill="{color}"/></g>'
        f'<g fill="#fff" text-anchor="middle" '
        f'font-family="Verdana,Geneva,DejaVu Sans,sans-serif" font-size="11">'
        f'<text x="{lw / 2}" y="14">{lbl}</text>'
        f'<text x="{lw + vw / 2}" y="14">{val}</text></g></svg>'
    )


def not_found_badge() -> str:
    return render_badge_svg("badge", "not found", COLOR_MUTED)


def _badge_content(badge_type: str, job: Optional[AnalysisJob]) -> Tuple[str, str, str]:
    label = badge_type.replace("-", " ")
    if job is None:
        return label, "no data", COLOR_MUTED

    metrics = job.metrics or {}
    if badge_type == "quality":
        score = job.score or 0.0
        color = COLOR_SUCCESS if score >= 80 else COLOR_WARNING if score >= 60 else COLOR_DANGER
        return label, f"{score}", color
    if badge_type == "tests":
        tests = metrics.get("tests", {})
        passed, failed = tests.get("passed", 0), tests.get("failed", 0)
        if passed + failed == 0 and metrics.get("test_status") == "could_not_run":
            return label, "could not run", COLOR_MUTED
        if passed + failed == 0:
            return label, "no tests", COLOR_WARNING
        color = COLOR_DANGER if failed else COLOR_SUCCESS
        return label, f"{passed} passed, {failed} failed", color
    if badge_type == "vulnerabilities":
        audit = metrics.get("audit", {})
        total = sum(int(audit.get(k, 0)) for k in ("critical", "high", "medium", "low"))
        if total == 0 and metrics.get("audit_status") != "ok":
            return label, "not run", COLOR_MUTED
        color = (COLOR_DANGER if audit.get("critical", 0)
                 else COLOR_WARNING if total else COLOR_SUCCESS)
        return label, str(total), color
    # last-scan
    done = job.completed_at
    return label, done.date().isoformat() if done else "no data", COLOR_SUCCESS


def get_badge_svg(db: Session, full_name: str, badge_type: str) -> Optional[str]:
    """Return the badge SVG, or None for an unknown/inactive repository or badge type."""
    if badge_type not in BADGE_TYPES:
        return None
    repo = db.query(Repository).filter(
        Repository.full_name == full_name, Repository.is_active.is_(True)
    ).first()
    if repo is None:
        return None

    client = get_redis_client()
    key = badge_cache_key(full_name, badge_type)
    cached = client.get(key)
    if cached is not None:
        return str(cached)

    job = (
        db.query(AnalysisJob)
        .filter(AnalysisJob.repository_id == repo.id, AnalysisJob.status == "COMPLETED")
        .order_by(AnalysisJob.id.desc())
        .first()
    )
    svg = render_badge_svg(*_badge_content(badge_type, job))
    client.set(key, svg, ex=BADGE_TTL_SECONDS)
    return svg
