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


def test_turkish_revision_binds_active_shape_and_changes_only_named_dimension():
    from aura_core.application.parametric_object_api import ParameterRevision, revise_prototype

    initial = {"shape": "kutu", "parameters_mm": {"width_mm": 30, "depth_mm": 20, "height_mm": 15}, "material": "ahşap"}
    missing = revise_prototype(ParameterRevision(**initial, command="yüksekliğini artır"))
    assert missing == {"status": "needs_amount", "message": "Yüksekliği kaç mm veya cm artırayım?",
                       "field": "height_mm", "current_mm": 15}
    enlarged = revise_prototype(ParameterRevision(**initial, command="yüksekliğini 1,2 cm artır"))
    assert enlarged["before_mm"] == 15 and enlarged["after_mm"] == 27
    assert enlarged["model"]["parameters_mm"] == {"width_mm": 30, "depth_mm": 20, "height_mm": 27}
    assert max(v[2] for v in enlarged["model"]["vertices_mm"]) == 27
    assert enlarged["model"]["material"] == "ahşap"
    narrowed = revise_prototype(ParameterRevision(**initial, command="genişliğini 5 mm azalt"))
    assert narrowed["after_mm"] == 25
    assert narrowed["model"]["parameters_mm"]["height_mm"] == 15
    with pytest.raises(ValueError):
        revise_prototype(ParameterRevision(**initial, command="yarıçapını 5 mm artır"))
    with pytest.raises(ValueError):
        revise_prototype(ParameterRevision(**initial, command="genişliğini 35 mm azalt"))
    assert initial["parameters_mm"]["width_mm"] == 30


def test_revision_http_rejects_non_local_and_returns_current_shape_without_side_effects():
    app = FastAPI()
    app.include_router(router)
    app.state.http_bearer_token = "a" * 40
    app.state.http_principal_id = "local_owner"
    headers = {"Authorization": "Bearer " + "a" * 40}
    body = {"shape": "silindir", "parameters_mm": {"radius_mm": 3, "height_mm": 8},
            "material": "mat", "command": "yüksekliğini 12 mm yap"}
    url = "/api/runtime/prototype-object/revise"
    with TestClient(app, base_url="http://127.0.0.1:8000", client=("127.0.0.1", 55000)) as http:
        assert http.post(url, json=body).status_code == 401
        result = http.post(url, json=body, headers=headers)
        assert result.status_code == 200 and result.json()["after_mm"] == 12
        assert result.json()["model"]["physically_validated"] is False
        assert "no-store" in result.headers["cache-control"]
        invalid = {**body, "parameters_mm": {"radius_mm": True, "height_mm": 8}}
        assert http.post(url, json=invalid, headers=headers).status_code == 422


def test_report_distinguishes_computed_geometry_and_rk4_from_physical_validity():
    import math
    from aura_core.application.parametric_object_api import PrototypeReportRequest, _technical_report
    result = _technical_report(PrototypeReportRequest(
        shape="kutu", parameters_mm={"width_mm": 30, "depth_mm": 20, "height_mm": 15}, material="metal",
        spring={"mass_kg": 1, "stiffness_n_per_m": 4, "damping_n_s_per_m": 0, "displacement_mm": 20},
    ))
    assert result["geometry"]["analytic_volume_mm3"] == 9000
    assert result["geometry"]["mesh_volume_mm3"] == pytest.approx(9000)
    assert result["physical_validation"] is False and result["language_model_used"] is False
    sim = result["simulation"]
    assert sim["integrator"] == "RK4" and sim["origin"] == "computed_numeric_no_model"
    assert sim["hardware_verified"] is False
    assert sim["samples"][-1]["time_seconds"] == pytest.approx(1)
    assert sim["samples"][-1]["displacement_m"] == pytest.approx(0.02 * math.cos(2), abs=1e-10)
    assert sim["samples"][-1]["mechanical_energy_j"] == pytest.approx(sim["samples"][0]["mechanical_energy_j"])
