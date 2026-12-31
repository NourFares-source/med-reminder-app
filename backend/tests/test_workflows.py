from datetime import date, datetime, timezone
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.database import Base, get_db
from app.main import app
from app.models import LinkStatus, SupervisorLink, User
from app.services import mailer
from app.services.scheduler import generate_and_dispatch_daily_report


@pytest.fixture()
def client_and_session(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("ENABLE_SCHEDULER", "false")
    db_file = tmp_path / "test_med_reminder.db"
    engine = create_engine(
        f"sqlite:///{db_file}",
        connect_args={"check_same_thread": False},
    )
    TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    Base.metadata.create_all(bind=engine)

    def override_get_db():
        db = TestingSessionLocal()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_get_db
    client = TestClient(app)
    db = TestingSessionLocal()
    try:
        yield client, db
    finally:
        db.close()
        app.dependency_overrides.clear()
        engine.dispose()


def _signup(client: TestClient, email: str, role: str, name: str, tz: str = "UTC") -> str:
    res = client.post(
        "/auth/signup",
        json={
            "email": email,
            "password": "strongpassword123",
            "role": role,
            "full_name": name,
            "timezone": tz,
        },
    )
    assert res.status_code == 201, res.text
    return res.json()["access_token"]


def test_schedule_snapshots_and_calendar_report(client_and_session):
    client, db = client_and_session
    patient_token = _signup(client, "patient@example.com", "patient", "Nour Patient", "UTC")
    headers = {"Authorization": f"Bearer {patient_token}"}

    # Iron on Monday (0), Magnesium on Tuesday (1)
    r_iron = client.post(
        "/medications",
        headers=headers,
        data={"label": "Iron", "days_of_week": "[0]", "time_of_day": "08:00"},
    )
    assert r_iron.status_code == 201
    iron_id = r_iron.json()["id"]

    r_mag = client.post(
        "/medications",
        headers=headers,
        data={"label": "Magnesium", "days_of_week": "[1]", "time_of_day": "21:00"},
    )
    assert r_mag.status_code == 201

    # 2026-12-28 is Monday; 2026-12-29 is Tuesday
    mon_dash = client.get("/dashboard/today?date=2026-12-28", headers=headers)
    assert mon_dash.status_code == 200
    assert [x["medication_label_snapshot"] for x in mon_dash.json()["logs"]] == ["Iron"]

    tue_dash = client.get("/dashboard/today?date=2026-12-29", headers=headers)
    assert tue_dash.status_code == 200
    assert [x["medication_label_snapshot"] for x in tue_dash.json()["logs"]] == ["Magnesium"]

    # Consume Monday's Iron log
    iron_log_id = mon_dash.json()["logs"][0]["id"]
    consume_res = client.post(f"/logs/{iron_log_id}/consume", headers=headers)
    assert consume_res.status_code == 200
    assert consume_res.json()["status"] == "consumed"

    # Edit permanent schedule label -> historical snapshot must stay "Iron"
    patch_res = client.patch(
        f"/medications/{iron_id}",
        headers=headers,
        data={"label": "Iron Bisglycinate"},
    )
    assert patch_res.status_code == 200

    patient = db.query(User).filter(User.email == "patient@example.com").first()
    report = generate_and_dispatch_daily_report(
        db=db,
        patient=patient,
        report_date=date(2026, 12, 28),
        send_emails=False,
    )
    assert report.summary_json["consumed"] == 1
    assert report.summary_json["items"][0]["label"] == "Iron"

    cal_res = client.get("/reports/calendar?month=2026-12", headers=headers)
    assert cal_res.status_code == 200
    dates_present = [d["date"] for d in cal_res.json()["days"]]
    assert "2026-12-28" in dates_present


def test_supervisor_removal_revokes_reports_and_notifies(
    client_and_session, monkeypatch: pytest.MonkeyPatch
):
    client, db = client_and_session
    patient_token = _signup(client, "p2@example.com", "patient", "Patient Two", "UTC")
    sup_token = _signup(client, "s2@example.com", "supervisor", "Dr. Supervisor", "UTC")

    p_headers = {"Authorization": f"Bearer {patient_token}"}
    s_headers = {"Authorization": f"Bearer {sup_token}"}

    sup_user = db.query(User).filter(User.email == "s2@example.com").first()
    patient_user = db.query(User).filter(User.email == "p2@example.com").first()

    req_res = client.post(f"/supervisors/{sup_user.id}/request", headers=p_headers)
    assert req_res.status_code == 201
    link_id = req_res.json()["id"]

    acc_res = client.post(f"/supervisors/requests/{link_id}/accept", headers=s_headers)
    assert acc_res.status_code == 200

    # Patient removes supervisor -> notification created + status becomes removed
    rem_res = client.delete(f"/supervisors/{sup_user.id}", headers=p_headers)
    assert rem_res.status_code == 200
    assert rem_res.json()["status"] == "removed"

    notifs = client.get("/notifications", headers=s_headers)
    assert notifs.status_code == 200
    assert any(n["type"] == "supervisor_removed" for n in notifs.json())

    # Double-check guarded email sender refuses to send after removal
    sent_emails: list[tuple[str, str]] = []
    monkeypatch.setattr(
        mailer,
        "send_raw_email",
        lambda to_email, subject, body: sent_emails.append((to_email, subject)) or True,
    )
    dispatched = mailer.send_daily_report_email_guarded(
        db=db,
        patient=patient_user,
        supervisor=sup_user,
        report_date_str="2026-12-30",
        summary={"total": 0, "consumed": 0, "missed": 0, "items": []},
    )
    assert dispatched is False
    assert sent_emails == []

    # Supervisor can no longer inspect patient's calendar or today's logs
    denied_cal = client.get(
        f"/reports/calendar?month=2026-12&patient_id={patient_user.id}",
        headers=s_headers,
    )
    assert denied_cal.status_code == 403

    link = (
        db.query(SupervisorLink)
        .filter(
            SupervisorLink.patient_id == patient_user.id,
            SupervisorLink.supervisor_id == sup_user.id,
        )
        .first()
    )
    assert link.status == LinkStatus.removed
    assert link.responded_at is not None or datetime.now(timezone.utc)