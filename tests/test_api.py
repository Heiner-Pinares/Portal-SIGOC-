from io import BytesIO
from pathlib import Path
from zipfile import ZipFile


def word_document():
    output = BytesIO()
    with ZipFile(output, "w") as archive:
        archive.writestr("[Content_Types].xml", "<Types />")
        archive.writestr("word/document.xml", "<document />")
    output.seek(0)
    return output


def test_campaign_search(logged_client):
    response = logged_client.get("/api/campanas/3504")
    assert response.status_code == 200
    assert response.json["campaign"]["code"] == "3504"
    assert len(response.json["records"]) == 3
    assert all(record["service_type"] == "CORE" for record in response.json["records"])
    assert all(record["plan"] and record["solution"] and record["sncode"]
               for record in response.json["records"])


def test_invalid_campaign_rejected(logged_client):
    assert logged_client.get("/api/campanas/35%20OR%201=1").status_code == 400


def test_preview_then_save_demo(logged_client, csrf):
    payload = {"campaign": "3504", "selected_keys": ["PL100-3504-1002"], "discount_type": "fixed", "discount_value": "10", "period": 12}
    headers = {"X-CSRF-Token": csrf}
    preview = logged_client.post("/api/ofertas/previsualizar", json=payload, headers=headers)
    assert preview.status_code == 200
    saved = logged_client.post("/api/ofertas/guardar", json=payload, headers=headers)
    assert saved.status_code == 200
    assert saved.json["mode"] == "demo"
    assert saved.json["committed"] is False


def test_save_requires_preview(logged_client, csrf):
    payload = {"campaign": "356", "selected_keys": ["PL356-356-3561"], "discount_type": "fixed", "discount_value": "10", "period": 12}
    response = logged_client.post("/api/ofertas/guardar", json=payload, headers={"X-CSRF-Token": csrf})
    assert response.status_code == 409


def test_state_update_demo(logged_client, csrf):
    response = logged_client.patch("/api/ofertas/PL100-3504-1001/estado", json={"state": "INACTIVO"}, headers={"X-CSRF-Token": csrf})
    assert response.status_code == 200
    assert response.json["row"]["estado_np"] == "INACTIVO"


def test_invalid_page_is_controlled(logged_client):
    response = logged_client.get("/api/ofertas?page=abc")
    assert response.status_code == 400
    assert response.json["error"] == "Número de página inválido"


def test_dwo_campaigns_are_listed_once(logged_client):
    response = logged_client.get("/api/dwo/campanas")
    assert response.status_code == 200
    assert response.json["rows"] == [
        {"campana": "3504", "dsc_campana": "CAMPAÑA DEMO 3504"},
        {"campana": "356", "dsc_campana": "CAMPAÑA DEMO 356"},
    ]


def test_dwo_offers_are_filtered_by_campaign(logged_client):
    response = logged_client.get("/api/dwo/campanas/3504/ofertas")
    assert response.status_code == 200
    assert response.json["campaign"] == "3504"
    assert [row["llave"] for row in response.json["rows"]] == ["PL100-3504-1001"]


def test_dwo_campaign_filter_rejects_invalid_code(logged_client):
    response = logged_client.get("/api/dwo/campanas/no-valida/ofertas")
    assert response.status_code == 400


def test_maintenance_pages_have_campaign_and_offer_selects(logged_client):
    validity = logged_client.get("/vigencia")
    state = logged_client.get("/estado")
    assert 'id="validity-campaign"' in validity.text
    assert 'id="validity-key"' in validity.text
    assert 'id="state-campaign"' in state.text
    assert 'id="state-key"' in state.text


def test_word_attachment_is_stored_in_single_folder_and_downloaded(app, logged_client, csrf):
    response = logged_client.post(
        "/api/ofertas/adjuntos",
        data={
            "campaign": "3504",
            "record_keys": '["PL100-3504-1001"]',
            "file": (word_document(), "sustento comercial.docx"),
        },
        headers={"X-CSRF-Token": csrf},
        content_type="multipart/form-data",
    )
    assert response.status_code == 201
    attachment = response.json["attachment"]
    files = list(Path(app.config["ATTACHMENT_STORAGE_PATH"]).glob("*.docx"))
    assert len(files) == 1
    assert not any(path.is_dir() for path in Path(app.config["ATTACHMENT_STORAGE_PATH"]).iterdir())

    download = logged_client.get(attachment["download_url"])
    assert download.status_code == 200
    assert "sustento_comercial.docx" in download.headers["Content-Disposition"]


def test_fake_word_attachment_is_rejected(logged_client, csrf):
    response = logged_client.post(
        "/api/ofertas/adjuntos",
        data={
            "campaign": "3504",
            "record_keys": '["PL100-3504-1001"]',
            "file": (BytesIO(b"not a word file"), "sustento.docx"),
        },
        headers={"X-CSRF-Token": csrf},
        content_type="multipart/form-data",
    )
    assert response.status_code == 422


def test_dwo_connection_error_is_controlled(logged_client):
    class BrokenDWO:
        def list_offers(self, *_args, **_kwargs):
            raise RuntimeError("ORA-01017")

    original = logged_client.application.extensions["dwo"]
    logged_client.application.extensions["dwo"] = BrokenDWO()
    try:
        response = logged_client.get("/api/ofertas")
    finally:
        logged_client.application.extensions["dwo"] = original

    assert response.status_code == 503
    assert response.json["error"].startswith("No se pudo consultar DWO")

