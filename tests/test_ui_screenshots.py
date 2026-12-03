"""UI mocks and screenshots (DESIGN.md procedure). Opt-in, because it rewrites files:

    WEB2LAB_UI=1 .venv/bin/pytest tests/test_ui_screenshots.py

- writes each screen's rendered HTML to docs/design/mocks/<DS-id>.html (no browser needed)
- screenshots every screen light and dark, at the largest (1920px) and smallest (320px)
  supported widths, into docs/design/screens/, and checks there is no horizontal
  scroll at 320px. Requests to the app are served in-process through the TestClient;
  the CDN scripts (Tailwind, HTMX, Chart.js) load from the network.
"""
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.auth.session import create_session
from app.models.analysis import AnalysisFinding, AnalysisJob
from app.models.class_group import ClassGroup, ClassStudent
from app.models.commit_event import CommitEvent
from app.models.repository import Repository
from app.models.user import User
from app.services.github import GitHubService

pytestmark = pytest.mark.skipif(
    os.environ.get("WEB2LAB_UI") != "1", reason="set WEB2LAB_UI=1 to regenerate mocks/screens"
)

DESIGN = Path(__file__).resolve().parent.parent / "docs" / "design"
NOW = datetime.now(timezone.utc)
SIZES = {"": (1920, 1080), ".320": (320, 720)}
GITHUB_REPOS = [
    {"id": gid, "name": name, "full_name": f"ana-dev/{name}", "private": private,
     "clone_url": f"https://github.com/ana-dev/{name}.git", "permissions": {"admin": True}}
    for gid, name, private in [
        (91001, "quality-dashboard", False), (91002, "a-very-long-repository-name", False),
        (91010, "new-project", False), (91011, "private-notes", True),
    ]
]


def _user(db: Session, gid: int, username: str, role: str = "developer") -> User:
    u = User(github_id=gid, username=username, role=role,
             avatar_url=f"https://avatars.githubusercontent.com/u/{gid}")
    db.add(u)
    db.commit()
    return u


def _repo(db: Session, owner: User, name: str, gid: int) -> Repository:
    r = Repository(github_repo_id=gid, name=name, full_name=f"{owner.username}/{name}",
                   owner_id=owner.id, clone_url=f"https://github.com/{owner.username}/{name}.git")
    db.add(r)
    db.commit()
    return r


def _jobs(db: Session, repo: Repository, scores: List[float], secrets_last: int = 0,
          tests_last: int = 8) -> List[AnalysisJob]:
    jobs = []
    prev: Optional[float] = None
    for i, score in enumerate(scores):
        last = i == len(scores) - 1
        total = tests_last if last else 4 + i
        job = AnalysisJob(
            repository_id=repo.id, commit_sha=f"{i:x}{repo.id:x}".ljust(40, "a"), branch="main",
            status="COMPLETED", score=score,
            started_at=NOW - timedelta(days=len(scores) - i, minutes=2),
            completed_at=NOW - timedelta(days=len(scores) - i),
            metrics={
                "lint_count": max(0, 12 - i * 2), "secrets_count": secrets_last if last else 0,
                "tests": {"passed": max(0, total - (1 if i == 2 else 0)),
                          "failed": 1 if i == 2 else 0, "total": total},
                "complexity": {"avg": round(6.5 - i * 0.4, 2), "max": 14 - i},
                "audit": {"critical": 0, "high": 1 if i < 3 else 0, "medium": 0, "low": 0},
                "languages": ["python", "javascript"],
                "comparison": {"has_previous": prev is not None,
                               "score_delta": round(score - prev, 1) if prev is not None else 0.0,
                               "lint_issues_delta": -2 if prev is not None else 0,
                               "avg_complexity_delta": -0.4 if prev is not None else 0.0},
            },
        )
        db.add(job)
        jobs.append(job)
        prev = score
    db.commit()
    return jobs


def seed(db: Session) -> Dict[str, Any]:
    dev = _user(db, 81001, "ana-dev")
    _user(db, 81002, "new-dev")  # empty dashboard
    prof = _user(db, 81003, "prof-ionescu", "profesor")
    admin = _user(db, 81004, "admin-root", "admin")
    s1, s2 = _user(db, 81005, "bogdan"), _user(db, 81006, "carla")

    app_repo = _repo(db, dev, "quality-dashboard", 91001)
    long_repo = _repo(db, dev, "a-very-long-repository-name-for-the-wrapping-check", 91002)
    jobs = _jobs(db, app_repo, [62.0, 70.5, 68.0, 81.0, 88.5])
    _jobs(db, long_repo, [55.0, 74.0])
    db.add_all([
        AnalysisFinding(job_id=jobs[-1].id, tool_name="ruff", category="lint", severity="warning",
                        file_path="app/services/report.py", line_number=14, rule_id="F401",
                        message="`os` imported but unused"),
        AnalysisFinding(job_id=jobs[-1].id, tool_name="complexity", category="complexity",
                        severity="warning", file_path="app/services/scoring.py", line_number=88,
                        rule_id="CYCLOMATIC_COMPLEXITY",
                        message="Function 'score' has high cyclomatic complexity (12 > 10)"),
        AnalysisFinding(job_id=jobs[-1].id, tool_name="secrets_scanner", category="secret",
                        severity="critical", file_path="config/settings.py", line_number=7,
                        rule_id="GitHub Token", message="Secret detected of type 'GitHub Token'",
                        secret_hash="3fa9c2d1"),
        AnalysisFinding(job_id=jobs[-1].id, tool_name="secrets_scanner", category="secret",
                        severity="info", file_path="tests/test_login.py", line_number=12,
                        rule_id="Generic Secret Assignment",
                        message="Secret detected of type 'Generic Secret Assignment' in test file",
                        secret_hash="9b1e77a0", details={"in_test_file": True}),
    ])
    jobs[-1].metrics = {**jobs[-1].metrics, "test_status": "could_not_run",
                        "test_error": "python: Dependency installation failed: "
                                      "ERROR: No matching distribution found for example"}
    for w in range(12):
        for c in range((w * 7) % 5 + 1):
            db.add(CommitEvent(repository_id=app_repo.id,
                               commit_sha=f"{w:02d}{c:02d}".ljust(40, "b"),
                               committed_at=NOW - timedelta(weeks=11 - w, hours=c * 5)))

    _repo(db, dev, "waiting-for-first-push", 91005)

    leaky = _repo(db, s1, "lab-03", 91003)
    _jobs(db, leaky, [71.0, 58.0], secrets_last=1, tests_last=0)
    crammed = _repo(db, s2, "lab-03", 91004)
    broken = _jobs(db, crammed, [84.0, 92.0])[-1]
    broken.metrics = {**broken.metrics, "test_status": "could_not_run",
                      "tests": {"passed": 0, "failed": 0, "total": 0}}
    for i in range(9):
        db.add(CommitEvent(repository_id=crammed.id, commit_sha=f"c{i}".ljust(40, "c"),
                           committed_at=NOW - timedelta(hours=2 + i * 4 if i < 8 else 24 * 9)))
    group = ClassGroup(name="Web 2 · Seria A", description="Laborator aplicații web",
                       teacher_id=prof.id)
    db.add(group)
    db.commit()
    db.add_all([ClassStudent(class_id=group.id, user_id=u.id) for u in (s1, s2, dev)])

    db.add_all([
        AnalysisJob(repository_id=app_repo.id, commit_sha="d" * 40, branch="feature/charts",
                    status="RUNNING", started_at=NOW - timedelta(seconds=40)),
        AnalysisJob(repository_id=long_repo.id, commit_sha="e" * 40, branch="main",
                    status="RUNNING", started_at=NOW - timedelta(hours=3)),
        AnalysisJob(repository_id=leaky.id, commit_sha="f" * 40, branch="main", status="QUEUED"),
    ])
    db.commit()
    return {"dev": dev, "prof": prof, "admin": admin, "new": db.query(User).filter_by(
        username="new-dev").one(), "repo": app_repo, "job": jobs[-1], "group": group}


def screens(data: Dict[str, Any]) -> List[Tuple[str, Optional[User], str]]:
    return [
        ("DS-002", data["dev"], "/dashboard"),
        ("DS-002.empty", data["new"], "/dashboard"),
        ("DS-003", data["dev"], f"/dashboard/repos/{data['repo'].id}"),
        ("DS-004", data["dev"], f"/dashboard/jobs/{data['job'].id}"),
        ("DS-005", None, "/u/ana-dev"),
        ("DS-005.signed-in", data["dev"], "/u/ana-dev"),
        ("DS-006", data["prof"], "/classes"),
        ("DS-007", data["prof"], f"/classes/{data['group'].id}"),
        ("DS-008", data["admin"], "/admin"),
        ("DS-011", data["dev"], "/docs"),
        ("DS-013", None, "/"),
    ]


def _login(client: TestClient, user: Optional[User]) -> None:
    client.cookies.clear()
    if user is not None:
        client.cookies.set("web2lab_session", create_session(user_id=user.id, role=user.role))


def test_write_mocks(client: TestClient, db_session: Session) -> None:
    data = seed(db_session)
    out = DESIGN / "mocks"
    out.mkdir(parents=True, exist_ok=True)
    for ds_id, user, path in screens(data):
        _login(client, user)
        resp = client.get(path, headers={"Accept": "text/html"})
        assert resp.status_code == 200, (ds_id, resp.text[:200])
        (out / f"{ds_id}.html").write_text(resp.text, encoding="utf-8")

    _login(client, data["dev"])
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(GitHubService, "list_user_repos", lambda self: GITHUB_REPOS)
        (out / "DS-012.html").write_text(client.get("/dashboard/connect").text, encoding="utf-8")

    badges = [client.get(f"/api/badges/ana-dev/quality-dashboard/{t}.svg").text
              for t in ("quality", "tests", "vulnerabilities", "last-scan")]
    badges.append(client.get("/api/badges/nobody/none/quality.svg").text)
    (out / "DS-009.html").write_text(
        "<!doctype html><meta charset='utf-8'><title>DS-009 · SVG badges</title>"
        "<body style='font-family:system-ui;padding:24px;display:grid;gap:12px'>"
        + "".join(f"<div>{b}</div>" for b in badges) + "</body>",
        encoding="utf-8",
    )


def test_screenshots(
    client: TestClient, db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    from playwright.sync_api import Route, sync_playwright

    data = seed(db_session)
    monkeypatch.setattr(GitHubService, "list_user_repos", lambda self: GITHUB_REPOS)
    out = DESIGN / "screens"
    out.mkdir(parents=True, exist_ok=True)

    def through_app(route: Route) -> None:
        req = route.request
        resp = client.request(req.method, req.url.replace("http://testserver", ""),
                              content=req.post_data_buffer,
                              headers={"Accept": req.headers.get("accept", "*/*")})
        route.fulfill(status=resp.status_code, body=resp.content,
                      headers={k: v for k, v in resp.headers.items()
                               if k.lower() != "content-length"})

    problems: List[str] = []
    with sync_playwright() as p:
        browser = p.chromium.launch()
        for theme in ("light", "dark"):
            for suffix, (w, h) in SIZES.items():
                ctx = browser.new_context(viewport={"width": w, "height": h},
                                          color_scheme=theme, reduced_motion="reduce")
                page = ctx.new_page()
                page.route("http://testserver/**", through_app)
                for ds_id, user, path in screens(data):
                    _login(client, user)
                    page.goto(f"http://testserver{path}", wait_until="networkidle")
                    page.wait_for_timeout(300)  # Tailwind play CDN + Chart.js first paint
                    if w == 320:
                        scroll = page.evaluate("document.documentElement.scrollWidth")
                        if scroll > w:
                            problems.append(f"{ds_id} scrolls horizontally at 320px ({scroll}px)")
                    page.screenshot(path=str(out / f"{ds_id}{suffix}.{theme}.png"), full_page=True)
                # DS-012: the connect dialog over the dashboard
                _login(client, data["dev"])
                page.goto("http://testserver/dashboard", wait_until="networkidle")
                page.click("#connect-open")
                page.wait_for_selector("#connect-list li")
                page.wait_for_timeout(300)
                if w == 320:
                    scroll = page.evaluate("document.documentElement.scrollWidth")
                    if scroll > w:
                        problems.append(f"DS-012 scrolls horizontally at 320px ({scroll}px)")
                page.screenshot(path=str(out / f"DS-012{suffix}.{theme}.png"))
                ctx.close()
        browser.close()
    assert not problems, problems
