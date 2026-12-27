from __future__ import annotations

import time
from uuid import uuid4

from fastapi import FastAPI, HTTPException, Request, Response

from app.config import DEFAULT_CONFIG
from app.logging_setup import configure_logging, log_event
from app.models import (
    AddMerchantRequest,
    BundleOrder,
    BundlePlan,
    Courier,
    CreateBundleRequest,
    DelaySubOrderRequest,
    ExpansionAnalyticsResponse,
    Merchant,
    OrderRecord,
    PlanRequest,
    RecommendationRequest,
    RecommendationResponse,
    SubOrder,
)
from app.planner import plan_bundle
from app.recommender import build_expansion_analytics, recommend_bundle_addons
from app.store import InMemoryStore

logger = configure_logging()
store = InMemoryStore()

app = FastAPI(
    title="Food Bundle Dispatch Service",
    description=(
        "Multi-pickup, single-dropoff food delivery microservice with fire_at kitchen sync, "
        "freshness SLAs, personalized habit recommendations, and merchant-expansion analytics."
    ),
    version="0.1.0",
)


@app.middleware("http")
async def structured_request_logging(request: Request, call_next) -> Response:
    started = time.perf_counter()
    req_id = uuid4().hex[:8]
    try:
        response = await call_next(request)
    except Exception as exc:
        duration_ms = round((time.perf_counter() - started) * 1000.0, 2)
        log_event(
            logger,
            "http_error",
            request_id=req_id,
            method=request.method,
            path=request.url.path,
            status_code=500,
            duration_ms=duration_ms,
            error_type=type(exc).__name__,
            content_length=request.headers.get("content-length"),
            transfer_encoding=request.headers.get("transfer-encoding"),
        )
        raise

    duration_ms = round((time.perf_counter() - started) * 1000.0, 2)
    log_event(
        logger,
        "http_request",
        request_id=req_id,
        method=request.method,
        path=request.url.path,
        status_code=response.status_code,
        duration_ms=duration_ms,
        req_content_length=request.headers.get("content-length"),
        resp_content_length=response.headers.get("content-length"),
        transfer_encoding=response.headers.get("transfer-encoding"),
    )
    response.headers["X-Request-ID"] = req_id
    return response


def _resolve_merchants(merchant_ids: list[str]) -> list[Merchant]:
    resolved: list[Merchant] = []
    for mid in merchant_ids:
        merchant = store.merchants.get(mid)
        if merchant is None:
            raise HTTPException(status_code=404, detail=f"Merchant not found: {mid}")
        resolved.append(merchant)
    return resolved


@app.get("/health")
def health() -> dict[str, object]:
    return {
        "status": "ok",
        "merchants": len(store.merchants),
        "couriers": len(store.couriers),
        "active_bundles": sum(1 for b in store.bundles.values() if b.status == "active"),
    }


@app.get("/merchants", response_model=list[Merchant])
def list_merchants() -> list[Merchant]:
    return list(store.merchants.values())


@app.post("/merchants", response_model=Merchant, status_code=201)
def upsert_merchant(merchant: Merchant) -> Merchant:
    store.merchants[merchant.id] = merchant
    return merchant


@app.get("/couriers", response_model=list[Courier])
def list_couriers() -> list[Courier]:
    return list(store.couriers.values())


@app.post("/couriers", response_model=Courier, status_code=201)
def upsert_courier(courier: Courier) -> Courier:
    store.couriers[courier.id] = courier
    return courier


@app.post("/history", response_model=OrderRecord, status_code=201)
def record_order_history(record: OrderRecord) -> OrderRecord:
    store.history.append(record)
    return record


@app.post("/bundles/plan", response_model=BundlePlan)
def preview_bundle_plan(request: PlanRequest) -> BundlePlan:
    merchants = _resolve_merchants(request.merchant_ids)
    plan = plan_bundle(
        merchants=merchants,
        couriers=list(store.couriers.values()),
        customer_location=request.customer_location,
        constraints=request.constraints,
        config=DEFAULT_CONFIG,
    )
    log_event(
        logger,
        "bundle_plan_computed",
        merchants=request.merchant_ids,
        feasible=plan.feasible,
        courier_id=plan.courier_id,
        detour_min=plan.detour_min,
        eta_min=plan.eta_min,
        rejection_reasons=plan.rejection_reasons,
    )
    return plan


@app.post("/bundles", response_model=BundleOrder, status_code=201)
def create_bundle(request: CreateBundleRequest) -> BundleOrder:
    merchants = _resolve_merchants(request.merchant_ids)
    plan = plan_bundle(
        merchants=merchants,
        couriers=list(store.couriers.values()),
        customer_location=request.customer_location,
        constraints=request.constraints,
        config=DEFAULT_CONFIG,
    )
    if not plan.feasible:
        raise HTTPException(
            status_code=409,
            detail={
                "message": "Bundle is not feasible under current freshness/detour constraints",
                "rejection_reasons": plan.rejection_reasons,
                "plan": plan.model_dump(),
            },
        )

    bundle = BundleOrder(
        id=f"bnd_{uuid4().hex[:10]}",
        user_id=request.user_id,
        customer_location=request.customer_location,
        suborders=[
            SubOrder(
                merchant_id=m.id,
                merchant_name=m.name,
                prep_time_min=m.prep_time_min,
                temp_zone=m.temp_zone,
                volume_units=m.default_volume_units,
            )
            for m in merchants
        ],
        plan=plan,
    )
    store.bundles[bundle.id] = bundle
    return bundle


@app.get("/bundles/{bundle_id}", response_model=BundleOrder)
def get_bundle(bundle_id: str) -> BundleOrder:
    bundle = store.bundles.get(bundle_id)
    if bundle is None:
        raise HTTPException(status_code=404, detail=f"Bundle not found: {bundle_id}")
    return bundle


@app.post("/bundles/{bundle_id}/add-merchant", response_model=BundleOrder)
def add_merchant_to_bundle(bundle_id: str, request: AddMerchantRequest) -> BundleOrder:
    bundle = store.bundles.get(bundle_id)
    if bundle is None:
        raise HTTPException(status_code=404, detail=f"Bundle not found: {bundle_id}")
    if bundle.status != "active":
        raise HTTPException(status_code=409, detail="Bundle is not active")
    if request.minutes_since_checkout > DEFAULT_CONFIG.post_checkout_window_min:
        raise HTTPException(
            status_code=409,
            detail=f"Post-checkout add-on window ({DEFAULT_CONFIG.post_checkout_window_min:.0f} min) expired",
        )

    new_merchant = store.merchants.get(request.merchant_id)
    if new_merchant is None:
        raise HTTPException(status_code=404, detail=f"Merchant not found: {request.merchant_id}")

    active_suborders = [s for s in bundle.suborders if s.status != "cancelled"]
    if any(s.merchant_id == new_merchant.id for s in active_suborders):
        raise HTTPException(status_code=409, detail="Merchant already in bundle")

    merchants = [store.merchants[s.merchant_id].model_copy(update={"prep_time_min": s.prep_time_min}) for s in active_suborders]
    merchants.append(new_merchant)

    plan = plan_bundle(
        merchants=merchants,
        couriers=list(store.couriers.values()),
        customer_location=bundle.customer_location,
        constraints=request.constraints,
        config=DEFAULT_CONFIG,
    )
    if not plan.feasible:
        raise HTTPException(
            status_code=409,
            detail={
                "message": "Cannot add merchant without breaking bundle SLA",
                "rejection_reasons": plan.rejection_reasons,
            },
        )

    bundle.suborders.append(
        SubOrder(
            merchant_id=new_merchant.id,
            merchant_name=new_merchant.name,
            prep_time_min=new_merchant.prep_time_min,
            temp_zone=new_merchant.temp_zone,
            volume_units=new_merchant.default_volume_units,
        )
    )
    bundle.plan = plan
    return bundle


@app.post("/bundles/{bundle_id}/suborders/{merchant_id}/delay", response_model=BundleOrder)
def delay_suborder(bundle_id: str, merchant_id: str, request: DelaySubOrderRequest) -> BundleOrder:
    bundle = store.bundles.get(bundle_id)
    if bundle is None:
        raise HTTPException(status_code=404, detail=f"Bundle not found: {bundle_id}")

    target = next((s for s in bundle.suborders if s.merchant_id == merchant_id and s.status != "cancelled"), None)
    if target is None:
        raise HTTPException(status_code=404, detail=f"Active suborder not found for merchant: {merchant_id}")

    target.prep_time_min = request.new_prep_time_min
    active_suborders = [s for s in bundle.suborders if s.status != "cancelled"]
    merchants = [store.merchants[s.merchant_id].model_copy(update={"prep_time_min": s.prep_time_min}) for s in active_suborders]
    bundle.plan = plan_bundle(
        merchants=merchants,
        couriers=list(store.couriers.values()),
        customer_location=bundle.customer_location,
        constraints=request.constraints,
        config=DEFAULT_CONFIG,
        already_dispatched=True,
    )
    log_event(
        logger,
        "bundle_replanned_after_delay",
        bundle_id=bundle_id,
        merchant_id=merchant_id,
        new_prep_time_min=request.new_prep_time_min,
        feasible=bundle.plan.feasible,
        rejection_reasons=bundle.plan.rejection_reasons,
    )
    return bundle


@app.post("/bundles/{bundle_id}/suborders/{merchant_id}/cancel", response_model=BundleOrder)
def cancel_suborder(bundle_id: str, merchant_id: str) -> BundleOrder:
    bundle = store.bundles.get(bundle_id)
    if bundle is None:
        raise HTTPException(status_code=404, detail=f"Bundle not found: {bundle_id}")

    target = next((s for s in bundle.suborders if s.merchant_id == merchant_id and s.status != "cancelled"), None)
    if target is None:
        raise HTTPException(status_code=404, detail=f"Active suborder not found for merchant: {merchant_id}")

    target.status = "cancelled"
    active_suborders = [s for s in bundle.suborders if s.status != "cancelled"]
    if not active_suborders:
        bundle.status = "cancelled"
        bundle.plan = BundlePlan(feasible=False, rejection_reasons=["all_suborders_cancelled"])
        return bundle

    merchants = [store.merchants[s.merchant_id].model_copy(update={"prep_time_min": s.prep_time_min}) for s in active_suborders]
    bundle.plan = plan_bundle(
        merchants=merchants,
        couriers=list(store.couriers.values()),
        customer_location=bundle.customer_location,
        config=DEFAULT_CONFIG,
    )
    return bundle


@app.post("/recommendations", response_model=RecommendationResponse)
def get_recommendations(request: RecommendationRequest) -> RecommendationResponse:
    _resolve_merchants(request.anchor_merchant_ids)
    response = recommend_bundle_addons(
        request=request,
        merchants=store.merchants,
        couriers=list(store.couriers.values()),
        history=store.history,
        opportunity_log=store.opportunity_log,
        config=DEFAULT_CONFIG,
    )
    log_event(
        logger,
        "recommendations_served",
        user_id=request.user_id,
        anchor_merchant_ids=request.anchor_merchant_ids,
        recommended_count=len(response.recommendations),
        missed_habit_count=len(response.missed_habits),
    )
    return response


@app.get("/analytics/expansion-signals", response_model=ExpansionAnalyticsResponse)
def get_expansion_signals() -> ExpansionAnalyticsResponse:
    return build_expansion_analytics(store.opportunity_log)
