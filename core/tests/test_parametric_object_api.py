from fastapi import FastAPI
from fastapi.testclient import TestClient
import pytest

from aura_core.application.parametric_object_api import create_prototype_object, router


def test_turkish_dimensions_generate_real_box_and_cylinder():
    box = create_prototype_object(
        "KUTU yüksekliği 1,5 cm; derinlik 2 cm ve GENİŞLİK 30 mm, malzeme ahşap oluştur."
    )
    assert box["shape"] == "kutu" and box["parameters_mm"] == {"height_mm": 15, "depth_mm": 20, "width_mm": 30}
    assert box["material"] == "ahşap" and len(box["triangles"]) == 12
    assert tuple(max(v[i] for v in box["vertices_mm"]) for i in range(3)) == (30, 20, 15)
    cylinder = create_prototype_object("silindir yarıçapı 12 mm, yükseklik 3 cm malzeme metal üret")
    assert cylinder["shape"] == "silindir" and max(v[2] for v in cylinder["vertices_mm"]) == 30
    assert max(v[0] for v in cylinder["vertices_mm"]) == 12
    assert len(cylinder["triangles"]) == 192 and not cylinder["manufacturing_approved"]


@pytest.mark.parametrize("command", [
    "kutu genişlik 30 mm, yükseklik 30 mm malzeme ahşap",
    "silindir yarıçap 12 mm, yükseklik 3 cm",
    "silindir yarıçap 12 mm yarıçap 13 mm yükseklik 3 cm malzeme metal",
    "silindir yarıçap 12 mm yükseklik 501 mm malzeme metal",
    "kutu genişlik -3 mm derinlik 25 mm yükseklik 12 mm malzeme mat",
    "kutu genişlik 10 mm derinlik 25 mm yükseklik 12 mm malzeme mat sonra başka işlem",
    "nesne genişlik 30 mm derinlik 20 mm yükseklik 15 mm malzeme mat",
])
def test_bad_prototype_has_no_approximate_or_implicit_output(command):
    with pytest.raises(ValueError):
        create_prototype_object(command)


def test_authenticated_local_owner_gets_editable_geometry_not_a_machine_command():
    app = FastAPI()
    app.include_router(router)
    app.state.http_bearer_token = "a" * 40
    app.state.http_principal_id = "local_owner"
    headers = {"Authorization": "Bearer " + "a" * 40}
    command = {"command": "kutu genişlik 30 mm derinlik 20 mm yükseklik 15 mm malzeme mat"}
    url = "/api/runtime/prototype-object"
    with TestClient(app, base_url="http://127.0.0.1:8000", client=("127.0.0.1", 55000)) as http:
        assert http.post(url, json=command).status_code == 401
        result = http.post(url, json=command, headers=headers)
        assert result.status_code == 200 and result.json()["parameters_mm"]["height_mm"] == 15
        assert result.json()["physically_validated"] is False
        assert "no-store" in result.headers["cache-control"]
        assert http.post(url, json={**command, "save_path": "ignored"}, headers=headers).status_code == 422
    with TestClient(app, base_url="http://127.0.0.1:8000", client=("192.0.2.10", 55000)) as http:
        assert http.post(url, json=command, headers=headers).status_code == 403
