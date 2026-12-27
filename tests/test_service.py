from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app.config import ServiceConfig
from app.geo import travel_time_min
from app.main import app, store
from app.models import GeoPoint

CUSTOMER_POINT = {"lat": 31.2345, "lon": 121.4775}


@pytest.fixture(autouse=True)
def reset_store() -> None:
    store.reset()


@pytest.fixture()
def client() -> TestClient:
    return TestClient(app)


def test_health_and_request_id_header(client: TestClient) -> None:
    resp = client.get("/health")
    assert resp.status_code == 200
    assert resp.headers.get("x-request-id")
    data = resp.json()
    assert data["status"] == "ok"
    assert data["merchants"] >= 5
    assert data["couriers"] >= 3


def test_realistic_urban_travel_times() -> None:
    # ~5 km straight line north-south (~0.045 deg latitude)
    a = GeoPoint(lat=31.2000, lon=121.4700)
    b = GeoPoint(lat=31.2450, lon=121.4700)
    cfg = ServiceConfig(city_road_factor=1.0)

    _, walk_min = travel_time_min(a, b, "walk", cfg)
    _, bike_min = travel_time_min(a, b, "bike", cfg)
    _, ebike_min = travel_time_min(a, b, "ebike", cfg)

    assert 60.0 <= walk_min <= 66.0
    assert 20.0 <= bike_min <= 23.0
    assert 14.0 <= ebike_min <= 16.5


def test_three_restaurant_bundle_picks_near_courier_and_respects_thermal_divider(client: TestClient) -> None:
    resp = client.post(
        "/bundles/plan",
        json={
            "customer_location": CUSTOMER_POINT,
            "merchant_ids": ["dumplings_main", "shuyi_near", "bakery_near"],
        },
    )
    assert resp.status_code == 200
    plan = resp.json()
    assert plan["feasible"] is True, plan["rejection_reasons"]
    assert len(plan["pickup_sequence"]) == 3
    assert plan["courier_id"] == "c_ebike_near"  # JIT dispatch picks closest capable courier, never far one
    assert plan["courier_dispatch_at_min"] is not None
    assert plan["detour_min"] <= 7.0
    assert plan["max_food_wait_min"] <= 20.0
    assert plan["total_volume_units"] == 4


def test_fire_at_sync_delays_faster_stop(client: TestClient) -> None:
    resp = client.post(
        "/bundles/plan",
        json={
            "customer_location": CUSTOMER_POINT,
            "merchant_ids": ["dumplings_main", "shuyi_near"],
        },
    )
    assert resp.status_code == 200
    plan = resp.json()
    assert plan["feasible"] is True
    stops_by_id = {s["merchant_id"]: s for s in plan["stops"]}
    # Slower dumplings (12 min) must start before or equal to faster milk tea (6 min).
    assert stops_by_id["dumplings_main"]["fire_at_min"] <= stops_by_id["shuyi_near"]["fire_at_min"]
    # No stop should leave courier waiting excessively.
    for stop in plan["stops"]:
        assert stop["courier_wait_min"] <= 4.0


def test_far_merchant_rejected_by_detour_budget(client: TestClient) -> None:
    resp = client.post(
        "/bundles/plan",
        json={
            "customer_location": CUSTOMER_POINT,
            "merchant_ids": ["dumplings_main", "shuyi_far"],
        },
    )
    assert resp.status_code == 200
    plan = resp.json()
    assert plan["feasible"] is False
    assert "detour_budget_exceeded" in plan["rejection_reasons"]


def test_tight_merchant_freshness_override_rejects_bundle(client: TestClient) -> None:
    # Even with generous global detour/wait limits, gelato_delicate (max_freshness_min=10.0)
    # cannot survive a ~3.5 km trip to the customer after pickup.
    far_customer = {"lat": 31.2600, "lon": 121.4850}
    resp = client.post(
        "/bundles/plan",
        json={
            "customer_location": far_customer,
            "merchant_ids": ["dumplings_main", "gelato_delicate"],
            "constraints": {"max_detour_min": 25.0, "max_food_wait_min": 30.0},
        },
    )
    assert resp.status_code == 200
    plan = resp.json()
    assert plan["feasible"] is False
    assert "freshness_sla_exceeded" in plan["rejection_reasons"]


def test_gelato_is_picked_up_last_when_feasible(client: TestClient) -> None:
    resp = client.post(
        "/bundles/plan",
        json={
            "customer_location": CUSTOMER_POINT,
            "merchant_ids": ["dumplings_main", "gelato_delicate", "sushi_mid"],
            "constraints": {"max_detour_min": 25.0, "max_food_wait_min": 30.0},
        },
    )
    assert resp.status_code == 200
    plan = resp.json()
    assert plan["feasible"] is True, plan["rejection_reasons"]
    gelato_stop = next(s for s in plan["stops"] if s["merchant_id"] == "gelato_delicate")
    assert gelato_stop["food_wait_until_dropoff_min"] <= 10.0


def test_recommendations_prioritize_user_habit_and_log_missed_branch(client: TestClient) -> None:
    resp = client.post(
        "/recommendations",
        json={
            "user_id": "user_demo",
            "customer_location": CUSTOMER_POINT,
            "anchor_merchant_ids": ["dumplings_main"],
            "hour_of_day": 19,
            "minutes_since_checkout": 2.0,
        },
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["post_checkout_window_open"] is True
    assert data["window_remaining_min"] == 8.0
    assert len(data["recommendations"]) >= 2

    top = data["recommendations"][0]
    assert top["merchant_id"] == "shuyi_near"
    assert top["free_delivery_eligible"] is True
    assert top["pair_count"] == 5
    assert "бесплатно" in top["prompt_text"]

    missed_ids = {m["merchant_id"] for m in data["missed_habits"]}
    assert "shuyi_far" in missed_ids

    analytics_resp = client.get("/analytics/expansion-signals")
    assert analytics_resp.status_code == 200
    analytics = analytics_resp.json()
    assert analytics["total_missed_opportunities"] >= 1
    assert any(s["missed_merchant_id"] == "shuyi_far" for s in analytics["signals"])


def test_recommendations_expired_window_disables_free_delivery(client: TestClient) -> None:
    resp = client.post(
        "/recommendations",
        json={
            "user_id": "user_demo",
            "customer_location": CUSTOMER_POINT,
            "anchor_merchant_ids": ["dumplings_main"],
            "minutes_since_checkout": 12.0,
        },
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["post_checkout_window_open"] is False
    assert data["window_remaining_min"] == 0.0
    assert all(not r["free_delivery_eligible"] for r in data["recommendations"])


def test_recommendations_cold_start_uses_global_cooccurrence(client: TestClient) -> None:
    resp = client.post(
        "/recommendations",
        json={
            "user_id": "user_brand_new",
            "customer_location": CUSTOMER_POINT,
            "anchor_merchant_ids": ["dumplings_main"],
            "minutes_since_checkout": 0.0,
        },
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["recommendations"][0]["merchant_id"] == "shuyi_near"
    assert "Популярная пара" in data["recommendations"][0]["reason"]


def test_bundle_lifecycle_add_delay_cancel(client: TestClient) -> None:
    # 1. Create bundle with dumplings
    create_resp = client.post(
        "/bundles",
        json={
            "user_id": "user_demo",
            "customer_location": CUSTOMER_POINT,
            "merchant_ids": ["dumplings_main"],
        },
    )
    assert create_resp.status_code == 201
    bundle = create_resp.json()
    bid = bundle["id"]

    # 2. Add Shuyi within window -> succeeds
    add_resp = client.post(
        f"/bundles/{bid}/add-merchant",
        json={"merchant_id": "shuyi_near", "minutes_since_checkout": 3.0},
    )
    assert add_resp.status_code == 200
    assert len(add_resp.json()["suborders"]) == 2

    # 3. Duplicate add -> 409
    dup_resp = client.post(
        f"/bundles/{bid}/add-merchant",
        json={"merchant_id": "shuyi_near", "minutes_since_checkout": 4.0},
    )
    assert dup_resp.status_code == 409

    # 4. Expired window -> 409
    exp_resp = client.post(
        f"/bundles/{bid}/add-merchant",
        json={"merchant_id": "bakery_near", "minutes_since_checkout": 15.0},
    )
    assert exp_resp.status_code == 409

    # 5. Kitchen delay on dumplings -> replans and flags infeasible courier wait / freshness
    delay_resp = client.post(
        f"/bundles/{bid}/suborders/dumplings_main/delay",
        json={"new_prep_time_min": 35.0},
    )
    assert delay_resp.status_code == 200
    assert delay_resp.json()["plan"]["feasible"] is False

    # 6. Cancel delayed suborder -> remaining suborder stays active & feasible
    cancel_resp = client.post(f"/bundles/{bid}/suborders/dumplings_main/cancel")
    assert cancel_resp.status_code == 200
    after_cancel = cancel_resp.json()
    assert after_cancel["status"] == "active"
    assert after_cancel["plan"]["feasible"] is True
    assert after_cancel["plan"]["pickup_sequence"] == ["shuyi_near"]


def test_create_bundle_rejects_infeasible_with_409(client: TestClient) -> None:
    resp = client.post(
        "/bundles",
        json={
            "user_id": "user_demo",
            "customer_location": CUSTOMER_POINT,
            "merchant_ids": ["dumplings_main", "shuyi_far"],
        },
    )
    assert resp.status_code == 409
    assert "detour_budget_exceeded" in resp.json()["detail"]["rejection_reasons"]
