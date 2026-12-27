from __future__ import annotations

from itertools import permutations

from app.config import DEFAULT_CONFIG, ServiceConfig
from app.geo import travel_time_min
from app.models import (
    BundleConstraints,
    BundlePlan,
    Courier,
    GeoPoint,
    Merchant,
    StopSchedule,
)


def _round2(value: float) -> float:
    return round(value, 2)


def _has_hot_and_cold(merchants: list[Merchant]) -> bool:
    zones = {m.temp_zone for m in merchants}
    return "hot" in zones and "cold" in zones


def _courier_feasibility_errors(
    courier: Courier,
    merchants: list[Merchant],
    constraints: BundleConstraints,
) -> list[str]:
    errors: list[str] = []
    if not courier.is_available:
        errors.append("courier_unavailable")
    total_volume = sum(m.default_volume_units for m in merchants)
    if courier.bag_capacity_units < total_volume:
        errors.append("bag_capacity_exceeded")
    if constraints.enforce_thermal_divider and _has_hot_and_cold(merchants) and not courier.has_thermal_divider:
        errors.append("thermal_divider_required")
    return errors


def _simulate_sequence(
    courier: Courier,
    ordered_merchants: list[Merchant],
    customer_location: GeoPoint,
    constraints: BundleConstraints,
    config: ServiceConfig,
    already_dispatched: bool = False,
) -> tuple[list[StopSchedule], float, float, float, float, float]:
    """Simulates pickup timeline with fire_at synchronization and JIT dispatch.

    Returns (stops, dispatch_at_min, eta_min, total_distance_km, total_courier_wait_min, max_food_wait_min).
    """
    first_dist_km, first_ride_min = travel_time_min(
        courier.location, ordered_merchants[0].location, courier.transport, config
    )
    if already_dispatched:
        dispatch_at_min = 0.0
    else:
        # Hold a nearby courier until the first kitchen is almost ready instead of waiting at the door.
        dispatch_at_min = max(0.0, ordered_merchants[0].prep_time_min - first_ride_min)

    current_time = dispatch_at_min
    prev_point = courier.location
    total_distance_km = 0.0
    total_courier_wait_min = 0.0
    raw_stops: list[dict[str, object]] = []

    for idx, merchant in enumerate(ordered_merchants):
        if idx == 0:
            dist_km, ride_min = first_dist_km, first_ride_min
        else:
            dist_km, ride_min = travel_time_min(prev_point, merchant.location, courier.transport, config)
        arrive_at = current_time + ride_min
        # Delay firing the kitchen until the courier is prep_time_min away so food arrives fresh.
        fire_at = max(0.0, arrive_at - merchant.prep_time_min)
        food_ready_at = fire_at + merchant.prep_time_min
        courier_wait = max(0.0, food_ready_at - arrive_at)
        depart_at = max(arrive_at, food_ready_at) + constraints.handoff_min

        raw_stops.append(
            {
                "merchant": merchant,
                "fire_at": fire_at,
                "food_ready_at": food_ready_at,
                "arrive_at": arrive_at,
                "courier_wait": courier_wait,
                "depart_at": depart_at,
                "travel_from_prev_min": ride_min,
                "distance_from_prev_km": dist_km,
            }
        )
        current_time = depart_at
        prev_point = merchant.location
        total_distance_km += dist_km
        total_courier_wait_min += courier_wait

    last_dist_km, last_ride_min = travel_time_min(prev_point, customer_location, courier.transport, config)
    eta_min = current_time + last_ride_min
    total_distance_km += last_dist_km

    stops: list[StopSchedule] = []
    max_food_wait_min = 0.0
    for item in raw_stops:
        merchant = item["merchant"]
        assert isinstance(merchant, Merchant)
        food_ready_at = float(item["food_ready_at"])
        food_wait = max(0.0, eta_min - food_ready_at)
        max_food_wait_min = max(max_food_wait_min, food_wait)
        stops.append(
            StopSchedule(
                merchant_id=merchant.id,
                merchant_name=merchant.name,
                fire_at_min=_round2(float(item["fire_at"])),
                food_ready_at_min=_round2(food_ready_at),
                courier_arrive_at_min=_round2(float(item["arrive_at"])),
                courier_wait_min=_round2(float(item["courier_wait"])),
                courier_depart_at_min=_round2(float(item["depart_at"])),
                travel_from_prev_min=_round2(float(item["travel_from_prev_min"])),
                distance_from_prev_km=_round2(float(item["distance_from_prev_km"])),
                food_wait_until_dropoff_min=_round2(food_wait),
                temp_zone=merchant.temp_zone,
                volume_units=merchant.default_volume_units,
            )
        )

    return stops, dispatch_at_min, eta_min, total_distance_km, total_courier_wait_min, max_food_wait_min


def _best_direct_baseline_eta(
    primary_merchant: Merchant,
    customer_location: GeoPoint,
    couriers: list[Courier],
    constraints: BundleConstraints,
    config: ServiceConfig,
    already_dispatched: bool = False,
) -> float | None:
    best_eta: float | None = None
    for courier in couriers:
        if _courier_feasibility_errors(courier, [primary_merchant], constraints):
            continue
        _, _, eta_min, _, _, _ = _simulate_sequence(
            courier,
            [primary_merchant],
            customer_location,
            constraints,
            config,
            already_dispatched=already_dispatched,
        )
        if best_eta is None or eta_min < best_eta:
            best_eta = eta_min
    return best_eta


def plan_bundle(
    merchants: list[Merchant],
    couriers: list[Courier],
    customer_location: GeoPoint,
    constraints: BundleConstraints | None = None,
    config: ServiceConfig = DEFAULT_CONFIG,
    already_dispatched: bool = False,
) -> BundlePlan:
    """Computes the optimal courier, pickup sequence, and fire_at schedule for 1..N merchants."""
    active_constraints = constraints or BundleConstraints(
        max_bundle_size=config.max_bundle_size,
        max_detour_min=config.max_detour_min,
        max_food_wait_min=config.max_food_wait_min,
        max_courier_wait_min=config.max_courier_wait_min,
        handoff_min=config.handoff_min,
    )

    total_volume = sum(m.default_volume_units for m in merchants)
    if not merchants:
        return BundlePlan(feasible=False, rejection_reasons=["no_merchants"])

    unique_ids = {m.id for m in merchants}
    if len(unique_ids) != len(merchants):
        return BundlePlan(feasible=False, rejection_reasons=["duplicate_merchants"], total_volume_units=total_volume)

    if len(merchants) > active_constraints.max_bundle_size:
        return BundlePlan(
            feasible=False,
            rejection_reasons=["bundle_size_exceeded"],
            total_volume_units=total_volume,
        )

    closed = [m.id for m in merchants if not m.is_open]
    if closed:
        return BundlePlan(
            feasible=False,
            rejection_reasons=["merchant_closed"],
            total_volume_units=total_volume,
        )

    available_couriers = [c for c in couriers if c.is_available]
    if not available_couriers:
        return BundlePlan(
            feasible=False,
            rejection_reasons=["no_available_couriers"],
            total_volume_units=total_volume,
        )

    baseline_eta = _best_direct_baseline_eta(
        merchants[0],
        customer_location,
        available_couriers,
        active_constraints,
        config,
        already_dispatched=already_dispatched,
    )

    best_feasible: BundlePlan | None = None
    best_fallback: BundlePlan | None = None
    courier_rejection_reasons: set[str] = set()

    for courier in available_couriers:
        cap_errors = _courier_feasibility_errors(courier, merchants, active_constraints)
        if cap_errors:
            courier_rejection_reasons.update(cap_errors)
            continue

        for perm in permutations(merchants):
            ordered = list(perm)
            stops, dispatch_at_min, eta_min, total_dist_km, total_wait_min, max_food_wait_min = _simulate_sequence(
                courier,
                ordered,
                customer_location,
                active_constraints,
                config,
                already_dispatched=already_dispatched,
            )
            detour_min = 0.0 if len(merchants) == 1 or baseline_eta is None else max(0.0, eta_min - baseline_eta)

            reasons: list[str] = []
            if len(merchants) > 1 and detour_min > active_constraints.max_detour_min:
                reasons.append("detour_budget_exceeded")
            if max_food_wait_min > active_constraints.max_food_wait_min:
                reasons.append("freshness_sla_exceeded")
            else:
                for stop, merchant in zip(stops, ordered):
                    if stop.food_wait_until_dropoff_min > merchant.max_freshness_min:
                        reasons.append("freshness_sla_exceeded")
                        break
            if any(stop.courier_wait_min > active_constraints.max_courier_wait_min for stop in stops):
                reasons.append("courier_wait_exceeded")

            dispatch_score = eta_min + 0.5 * total_wait_min + 0.2 * total_dist_km
            candidate = BundlePlan(
                feasible=len(reasons) == 0,
                rejection_reasons=sorted(set(reasons)),
                courier_id=courier.id,
                courier_name=courier.name,
                courier_transport=courier.transport,
                courier_dispatch_at_min=_round2(dispatch_at_min),
                pickup_sequence=[m.id for m in ordered],
                stops=stops,
                eta_min=_round2(eta_min),
                baseline_direct_eta_min=_round2(baseline_eta) if baseline_eta is not None else _round2(eta_min),
                detour_min=_round2(detour_min),
                total_distance_km=_round2(total_dist_km),
                total_courier_wait_min=_round2(total_wait_min),
                max_food_wait_min=_round2(max_food_wait_min),
                dispatch_score=_round2(dispatch_score),
                total_volume_units=total_volume,
            )

            if candidate.feasible:
                if best_feasible is None or (candidate.dispatch_score or 0.0) < (best_feasible.dispatch_score or 0.0):
                    best_feasible = candidate
            else:
                if best_fallback is None or (candidate.dispatch_score or 0.0) < (best_fallback.dispatch_score or 0.0):
                    best_fallback = candidate

    if best_feasible is not None:
        return best_feasible

    if best_fallback is not None:
        return best_fallback

    return BundlePlan(
        feasible=False,
        rejection_reasons=sorted(courier_rejection_reasons or {"no_feasible_courier"}),
        total_volume_units=total_volume,
    )
