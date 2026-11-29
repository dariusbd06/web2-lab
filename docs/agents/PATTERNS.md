# Patterns — web2-lab

<!-- graffino-agentic:begin v1 -->
> How we build things here. Copy only `approved` entries. `candidate` = seen once or
> not yet confirmed; agents add these freely. Promotion needs the user's OK.
<!-- graffino-agentic:end -->

## Index
- PATTERN-001 · Isolated in-memory SQLite fixture with StaticPool for testing · candidate

---

## PATTERN-001 · Isolated in-memory SQLite fixture with StaticPool for testing
- **Status:** candidate
- **Date:** 2026-11-29
- **How:** Se creează un engine SQLAlchemy cu URL-ul `sqlite:///:memory:`, `connect_args={"check_same_thread": False}` și `poolclass=StaticPool`. În fixture-ul de test se deschide o conexiune și o tranzacție cu rollback la final pentru a asigura izolarea completă a testelor. Se suprascriu dependințele `get_db` și `get_settings` ale aplicației FastAPI prin `app.dependency_overrides`.
- **Example:** Vezi `tests/conftest.py`, `tests/test_health.py` și `tests/test_models.py`.
- **Source:** agent · confidence high
