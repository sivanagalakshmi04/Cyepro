import io
import os
import tempfile
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from reportlab.pdfgen import canvas


@pytest.fixture()
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    monkeypatch.setenv("SEED_DEMO_DATA", "true")
    monkeypatch.setenv("GEMINI_API_KEY", "")
    monkeypatch.setenv("OPENAI_API_KEY", "")
    monkeypatch.setenv("GROQ_API_KEY", "")

    import importlib
    from app import config, database, main, pdf_processor, rag, seed_brochures

    importlib.reload(config)
    importlib.reload(database)
    importlib.reload(pdf_processor)
    importlib.reload(rag)
    importlib.reload(seed_brochures)
    importlib.reload(main)

    with TestClient(main.app) as tc:
        yield tc


def _make_sample_pdf_bytes(text: str) -> bytes:
    buf = io.BytesIO()
    c = canvas.Canvas(buf)
    c.drawString(72, 750, text)
    c.showPage()
    c.save()
    return buf.getvalue()


def test_auth_protection_and_seed_brochures(client: TestClient):
    # Unauthenticated access must be blocked
    assert client.get("/api/documents").status_code == 401
    assert client.post("/api/chat", json={"message": "Hello"}).status_code == 401

    # Demo user login works
    resp = client.post(
        "/api/auth/login",
        json={
            "email": "consultant@hyundai-assistant.com",
            "password": "Hyundai@2026",
        },
    )
    assert resp.status_code == 200
    token = resp.json()["access_token"]
    headers = {"Authorization": f"Bearer {token}"}

    # 4 seeded brochures should be indexed
    docs_resp = client.get("/api/documents", headers=headers)
    assert docs_resp.status_code == 200
    docs = docs_resp.json()["documents"]
    models = {d["vehicle_model"] for d in docs}
    assert {"Alcazar", "Creta", "i20", "Aura"} <= models
    assert all(d["status"] == "indexed" for d in docs)

    # PDF file viewing works and includes embedded car photos (> 35 KB)
    first_id = docs[0]["id"]
    pdf_resp = client.get(f"/api/documents/{first_id}/file", headers=headers)
    assert pdf_resp.status_code == 200
    assert pdf_resp.headers["content-type"] == "application/pdf"
    assert len(pdf_resp.content) > 35000

    # Static car images are served cleanly
    for img_name in ("alcazar.jpg", "creta.jpg", "i20.jpg", "aura.jpg"):
        img_r = client.get(f"/static/images/{img_name}")
        assert img_r.status_code == 200


def test_register_upload_and_delete_brochure(client: TestClient):
    reg = client.post(
        "/api/auth/register",
        json={
            "full_name": "Test Reviewer",
            "email": "reviewer@example.com",
            "password": "Password123!",
        },
    )
    assert reg.status_code == 201 or reg.status_code == 200
    headers = {"Authorization": f"Bearer {reg.json()['access_token']}"}

    pdf_bytes = _make_sample_pdf_bytes(
        "Hyundai Verna Brochure: 1.5L Turbo GDi Petrol 160 PS, 6 Airbags, Level 2 ADAS."
    )
    upload_resp = client.post(
        "/api/documents/upload",
        headers=headers,
        files={"file": ("Hyundai_Verna.pdf", pdf_bytes, "application/pdf")},
        data={"vehicle_model": "Verna"},
    )
    assert upload_resp.status_code == 201
    doc_id = upload_resp.json()["document"]["id"]

    # Check chunks indexed
    chunks_resp = client.get(f"/api/documents/{doc_id}/chunks", headers=headers)
    assert chunks_resp.status_code == 200
    assert chunks_resp.json()["document"]["status"] == "indexed"
    assert len(chunks_resp.json()["chunks"]) >= 1

    # Delete brochure
    del_resp = client.delete(f"/api/documents/{doc_id}", headers=headers)
    assert del_resp.status_code == 200


def test_rag_capabilities_and_grounding(client: TestClient):
    login = client.post(
        "/api/auth/login",
        json={
            "email": "consultant@hyundai-assistant.com",
            "password": "Hyundai@2026",
        },
    )
    headers = {"Authorization": f"Bearer {login.json()['access_token']}"}

    # 1. Alcazar features
    r1 = client.post(
        "/api/chat",
        headers=headers,
        json={"message": "List key features of Hyundai Alcazar"},
    )
    assert r1.status_code == 200
    ans1 = r1.json()["assistant_message"]["content"]
    assert "Alcazar" in ans1
    assert len(r1.json()["assistant_message"]["sources"]) >= 1

    # 2. Alcazar vs Creta comparison
    r2 = client.post(
        "/api/chat",
        headers=headers,
        json={"message": "Compare Hyundai Alcazar and Hyundai Creta engine and safety"},
    )
    assert r2.status_code == 200
    ans2 = r2.json()["assistant_message"]["content"]
    assert "Alcazar" in ans2 and "Creta" in ans2
    assert "|" in ans2  # Comparison table rendered

    # 3. i20 vs Aura recommendation
    r3 = client.post(
        "/api/chat",
        headers=headers,
        json={"message": "Recommend between i20 and Aura for city driving and boot space"},
    )
    assert r3.status_code == 200
    ans3 = r3.json()["assistant_message"]["content"]
    assert "i20" in ans3 and "Aura" in ans3
    assert "402" in ans3 or "311" in ans3

    # 4. Grounding refusal for unuploaded vehicle
    r4 = client.post(
        "/api/chat",
        headers=headers,
        json={"message": "Tell me the battery range of the Hyundai Palisade"},
    )
    assert r4.status_code == 200
    ans4 = r4.json()["assistant_message"]["content"]
    assert "do not contain information" in ans4.lower()

    # 5. Grounding refusal for unsupported topic (price) on uploaded vehicle
    r5 = client.post(
        "/api/chat",
        headers=headers,
        json={"message": "What is the ex-showroom price of the Hyundai Alcazar?"},
    )
    assert r5.status_code == 200
    ans5 = r5.json()["assistant_message"]["content"]
    assert "do not contain information" in ans5.lower()

    # 6. Alcazar variant comparison renders structured table
    r6 = client.post(
        "/api/chat",
        headers=headers,
        json={"message": "Compare all Hyundai Alcazar variants"},
    )
    assert r6.status_code == 200
    ans6 = r6.json()["assistant_message"]["content"]
    assert "Executive" in ans6 and "Signature" in ans6 and "|" in ans6
