from __future__ import annotations

from datetime import datetime, timezone
from typing import Literal

from pydantic import BaseModel, Field

TransportMode = Literal["walk", "bike", "ebike", "car"]
TempZone = Literal["hot", "cold", "ambient"]
SubOrderStatus = Literal["pending", "preparing", "ready", "picked_up", "cancelled"]
BundleStatus = Literal["active", "cancelled", "completed"]


class GeoPoint(BaseModel):
    lat: float = Field(..., ge=-90.0, le=90.0)
    lon: float = Field(..., ge=-180.0, le=180.0)


class Merchant(BaseModel):
    id: str
    name: str
    brand: str
    category: str
    location: GeoPoint
    prep_time_min: float = Field(..., ge=1.0, le=120.0)
    temp_zone: TempZone = "hot"
    default_volume_units: int = Field(default=1, ge=1, le=20)
    max_freshness_min: float = Field(default=20.0, ge=5.0, le=120.0)
    is_open: bool = True


class Courier(BaseModel):
    id: str
    name: str
    location: GeoPoint
    transport: TransportMode = "ebike"
    bag_capacity_units: int = Field(default=6, ge=1, le=30)
    has_thermal_divider: bool = True
    is_available: bool = True


class OrderRecord(BaseModel):
    user_id: str
    merchant_ids: list[str]
    hour_of_day: int = Field(..., ge=0, le=23)
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class BundleConstraints(BaseModel):
    max_bundle_size: int = Field(default=3, ge=2, le=4)
    max_detour_min: float = Field(default=7.0, gt=0.0, le=60.0)
    max_food_wait_min: float = Field(default=20.0, gt=0.0, le=90.0)
    max_courier_wait_min: float = Field(default=4.0, ge=0.0, le=30.0)
    handoff_min: float = Field(default=2.5, ge=0.0, le=15.0)
    enforce_thermal_divider: bool = True


class StopSchedule(BaseModel):
    merchant_id: str
    merchant_name: str
    fire_at_min: float
    food_ready_at_min: float
    courier_arrive_at_min: float
    courier_wait_min: float
    courier_depart_at_min: float
    travel_from_prev_min: float
    distance_from_prev_km: float
    food_wait_until_dropoff_min: float
    temp_zone: TempZone
    volume_units: int


class BundlePlan(BaseModel):
    feasible: bool
    rejection_reasons: list[str] = Field(default_factory=list)
    courier_id: str | None = None
    courier_name: str | None = None
    courier_transport: TransportMode | None = None
    courier_dispatch_at_min: float | None = None
    pickup_sequence: list[str] = Field(default_factory=list)
    stops: list[StopSchedule] = Field(default_factory=list)
    eta_min: float | None = None
    baseline_direct_eta_min: float | None = None
    detour_min: float | None = None
    total_distance_km: float | None = None
    total_courier_wait_min: float | None = None
    max_food_wait_min: float | None = None
    dispatch_score: float | None = None
    total_volume_units: int = 0


class PlanRequest(BaseModel):
    customer_location: GeoPoint
    merchant_ids: list[str] = Field(..., min_length=1, max_length=4)
    constraints: BundleConstraints = Field(default_factory=BundleConstraints)


class RecommendationRequest(BaseModel):
    user_id: str
    customer_location: GeoPoint
    anchor_merchant_ids: list[str] = Field(..., min_length=1, max_length=3)
    hour_of_day: int | None = Field(default=None, ge=0, le=23)
    minutes_since_checkout: float = Field(default=0.0, ge=0.0)
    limit: int = Field(default=5, ge=1, le=20)
    constraints: BundleConstraints = Field(default_factory=BundleConstraints)


class RecommendedMerchant(BaseModel):
    merchant_id: str
    merchant_name: str
    brand: str
    category: str
    reason: str
    prompt_text: str
    habit_score: float
    pair_count: int
    free_delivery_eligible: bool
    detour_min: float
    eta_min: float
    eta_delta_min: float
    assigned_courier_id: str | None = None
    pickup_sequence: list[str] = Field(default_factory=list)


class MissedHabitMerchant(BaseModel):
    merchant_id: str
    merchant_name: str
    brand: str
    habit_score: float
    pair_count: int
    rejection_reasons: list[str]
    distance_from_anchor_km: float


class RecommendationResponse(BaseModel):
    user_id: str
    anchor_merchant_ids: list[str]
    post_checkout_window_open: bool
    window_remaining_min: float
    recommendations: list[RecommendedMerchant]
    missed_habits: list[MissedHabitMerchant]


class MissedOpportunity(BaseModel):
    id: str
    user_id: str
    anchor_merchant_ids: list[str]
    missed_merchant_id: str
    missed_brand: str
    corridor_point: GeoPoint
    distance_from_anchor_km: float
    rejection_reasons: list[str]
    recorded_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class ExpansionSignal(BaseModel):
    anchor_merchant_id: str
    missed_merchant_id: str
    missed_brand: str
    missed_count: int
    avg_distance_from_anchor_km: float
    suggested_location: GeoPoint
    top_rejection_reason: str
    recommendation: str


class ExpansionAnalyticsResponse(BaseModel):
    total_missed_opportunities: int
    signals: list[ExpansionSignal]


class SubOrder(BaseModel):
    merchant_id: str
    merchant_name: str
    prep_time_min: float
    temp_zone: TempZone
    volume_units: int
    status: SubOrderStatus = "preparing"


class BundleOrder(BaseModel):
    id: str
    user_id: str
    customer_location: GeoPoint
    suborders: list[SubOrder]
    status: BundleStatus = "active"
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    plan: BundlePlan


class CreateBundleRequest(BaseModel):
    user_id: str
    customer_location: GeoPoint
    merchant_ids: list[str] = Field(..., min_length=1, max_length=4)
    constraints: BundleConstraints = Field(default_factory=BundleConstraints)


class AddMerchantRequest(BaseModel):
    merchant_id: str
    minutes_since_checkout: float = Field(default=0.0, ge=0.0)
    constraints: BundleConstraints = Field(default_factory=BundleConstraints)


class DelaySubOrderRequest(BaseModel):
    new_prep_time_min: float = Field(..., ge=1.0, le=120.0)
    constraints: BundleConstraints = Field(default_factory=BundleConstraints)
