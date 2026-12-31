from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)


def test_signup_and_login_flow():
    # Register a patient
    signup_res = client.post(
        "/auth/signup",
        json={
            "email": "patient_test@example.com",
            "password": "securepassword123",
            "role": "patient",
            "full_name": "Test Patient",
            "timezone": "Asia/Beirut",
        },
    )
    assert signup_res.status_code in (201, 409)

    # Log in
    login_res = client.post(
        "/auth/login",
        json={"email": "patient_test@example.com", "password": "securepassword123"},
    )
    assert login_res.status_code == 200
    token = login_res.json()["access_token"]

    # Fetch /auth/me
    me_res = client.get("/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert me_res.status_code == 200
    assert me_res.json()["role"] == "patient"