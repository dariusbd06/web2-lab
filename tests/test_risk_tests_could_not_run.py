"""D-014: a Semnal de Risc when the latest Analiză could not run the tests."""
import csv
import io
from typing import Any, Dict, Optional

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.auth.session import create_session
from app.models.analysis import AnalysisJob
from app.models.class_group import ClassGroup, ClassStudent
from app.models.repository import Repository
from app.models.user import User
from app.services.risk import compute_repo_risk

SIGNAL = "tests_could_not_run"


def _user(db: Session, gid: int, username: str, role: str = "developer") -> User:
    user = User(github_id=gid, username=username, role=role)
    db.add(user)
    db.commit()
    return user


def _repo(db: Session, owner: User) -> Repository:
    repo = Repository(github_repo_id=owner.github_id * 10, name="lab",
                      full_name=f"{owner.username}/lab", owner_id=owner.id,
                      clone_url="https://github.com/x/lab.git")
    db.add(repo)
    db.commit()
    return repo


def _job(db: Session, repo: Repository, state: Optional[str], total: int,
         status: str = "COMPLETED") -> None:
    metrics: Dict[str, Any] = {"secrets_count": 0,
                               "tests": {"passed": total, "failed": 0, "total": total}}
    if state:
        metrics["test_status"] = state
    db.add(AnalysisJob(repository_id=repo.id, commit_sha="a" * 40, branch="main",
                       status=status, score=100.0, metrics=metrics))
    db.commit()


@pytest.mark.parametrize("state, total, signals", [
    ("could_not_run", 0, [SIGNAL]),
    ("could_not_run", 4, [SIGNAL]),  # one language ran, another could not
    ("none", 0, ["zero_tests"]),
    ("disabled", 0, ["zero_tests"]),
    ("ok", 4, []),
    (None, 4, []),  # analyses stored before test_status existed
])
def test_signal_follows_latest_completed_analysis(
    db_session: Session, state: Optional[str], total: int, signals: list
) -> None:
    repo = _repo(db_session, _user(db_session, 9501, "s1"))
    _job(db_session, repo, state, total)
    assert compute_repo_risk(db_session, repo, None)["signals"] == signals


def test_signal_clears_after_tests_run_again(db_session: Session) -> None:
    repo = _repo(db_session, _user(db_session, 9501, "s1"))
    _job(db_session, repo, "could_not_run", 0)
    _job(db_session, repo, "ok", 3)
    _job(db_session, repo, "could_not_run", 0, status="FAILED")  # not completed: ignored
    assert compute_repo_risk(db_session, repo, None)["signals"] == []


def test_professor_sees_signal_on_class_page_and_exports(
    client: TestClient, db_session: Session
) -> None:
    prof = _user(db_session, 9500, "prof", "profesor")
    student = _user(db_session, 9501, "s1")
    _job(db_session, _repo(db_session, student), "could_not_run", 0)
    group = ClassGroup(name="c", teacher_id=prof.id)
    db_session.add(group)
    db_session.commit()
    db_session.add(ClassStudent(class_id=group.id, user_id=student.id))
    db_session.commit()
    client.cookies.set("web2lab_session", create_session(user_id=prof.id, role=prof.role))

    page = client.get(f"/classes/{group.id}").text
    assert f'data-signal="{SIGNAL}"' in page
    assert "Tests could not run" in page

    [row] = client.get(f"/api/classes/{group.id}/export?format=json").json()["students"]
    assert (row["risk_signals"], row["alert_count"]) == ([SIGNAL], 1)
    text = client.get(f"/api/classes/{group.id}/export?format=csv").text
    [line] = list(csv.DictReader(io.StringIO(text)))
    assert (line[SIGNAL], line["zero_tests"], line["risk_signals"]) == ("True", "False", SIGNAL)
    assert text.splitlines()[0].endswith(f",{SIGNAL}")  # appended: existing columns keep place


def test_guide_mentions_the_signal(client: TestClient) -> None:
    assert "professors see a risk signal" in client.get("/docs").text
