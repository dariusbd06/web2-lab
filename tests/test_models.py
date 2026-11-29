from sqlalchemy.orm import Session

from app.models.analysis import AnalysisFinding, AnalysisJob
from app.models.class_group import ClassGroup, ClassStudent
from app.models.repository import Repository
from app.models.user import User


def test_create_user(db_session: Session):
    user = User(
        github_id=123456,
        username="octocat",
        email="octocat@github.com",
        avatar_url="https://avatars.githubusercontent.com/u/123456",
        role="developer",
    )
    db_session.add(user)
    db_session.commit()
    db_session.refresh(user)

    assert user.id is not None
    assert user.username == "octocat"
    assert user.role == "developer"
    assert repr(user) == "<User id=1 username=octocat role=developer>"


def test_user_roles_developer_profesor_admin(db_session: Session):
    dev = User(github_id=1, username="dev1", role="developer")
    prof = User(github_id=2, username="prof1", role="profesor")
    admin = User(github_id=3, username="admin1", role="admin")

    db_session.add_all([dev, prof, admin])
    db_session.commit()

    assert dev.role == "developer"
    assert prof.role == "profesor"
    assert admin.role == "admin"


def test_create_repository_and_relationship(db_session: Session):
    user = User(github_id=101, username="developer-one", role="developer")
    db_session.add(user)
    db_session.commit()

    repo = Repository(
        github_repo_id=98765,
        name="project-alpha",
        full_name="developer-one/project-alpha",
        owner_id=user.id,
        clone_url="https://github.com/developer-one/project-alpha.git",
        default_branch="main",
        webhook_secret="sec_12345",
    )
    db_session.add(repo)
    db_session.commit()
    db_session.refresh(repo)

    assert repo.id is not None
    assert repo.owner.username == "developer-one"
    assert len(user.repositories) == 1
    assert user.repositories[0].name == "project-alpha"


def test_create_analysis_job_and_findings(db_session: Session):
    user = User(github_id=202, username="dev-coder", role="developer")
    db_session.add(user)
    db_session.commit()

    repo = Repository(
        github_repo_id=55555,
        name="web-app",
        full_name="dev-coder/web-app",
        owner_id=user.id,
        clone_url="https://github.com/dev-coder/web-app.git",
    )
    db_session.add(repo)
    db_session.commit()

    job = AnalysisJob(
        repository_id=repo.id,
        commit_sha="a" * 40,
        branch="main",
        delivery_id="delivery-uuid-1",
        status="COMPLETED",
        score=92.5,
    )
    db_session.add(job)
    db_session.commit()

    # D-004: secret_hash must be partial hash (max 8 hex chars), never store plain secret
    finding = AnalysisFinding(
        job_id=job.id,
        tool_name="entropy",
        category="secret",
        severity="critical",
        file_path="config/keys.py",
        line_number=12,
        rule_id="SEC001",
        message="High Shannon entropy detected in variable ASSIGNMENT",
        secret_hash="a1b2c3d4",
        details={"entropy": 4.85},
    )
    db_session.add(finding)
    db_session.commit()

    assert job.id is not None
    assert len(job.findings) == 1
    assert job.findings[0].secret_hash == "a1b2c3d4"
    assert len(job.findings[0].secret_hash) <= 8


def test_create_class_group_and_student_enrollment(db_session: Session):
    teacher = User(github_id=301, username="prof-smith", role="profesor")
    student = User(github_id=302, username="student-jane", role="developer")
    db_session.add_all([teacher, student])
    db_session.commit()

    class_group = ClassGroup(
        name="Web Development 2026",
        description="P29 Code Review & Testing Lab",
        teacher_id=teacher.id,
    )
    db_session.add(class_group)
    db_session.commit()

    enrollment = ClassStudent(
        class_id=class_group.id,
        user_id=student.id,
    )
    db_session.add(enrollment)
    db_session.commit()

    assert class_group.teacher.username == "prof-smith"
    assert len(class_group.students) == 1
    assert class_group.students[0].student.username == "student-jane"
