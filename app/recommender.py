from __future__ import annotations

from collections import Counter, defaultdict
from datetime import datetime, timezone
from uuid import uuid4

from app.config import DEFAULT_CONFIG, ServiceConfig
from app.geo import midpoint, urban_distance_km
from app.models import (
    BundleConstraints,
    Courier,
    ExpansionAnalyticsResponse,
    ExpansionSignal,
    GeoPoint,
    Merchant,
    MissedHabitMerchant,
    MissedOpportunity,
    OrderRecord,
    RecommendationRequest,
    RecommendationResponse,
    RecommendedMerchant,
)
from app.planner import plan_bundle


def _compute_habit_scores(
    user_id: str,
    anchor_ids: set[str],
    history: list[OrderRecord],
    hour_of_day: int | None,
) -> dict[str, tuple[float, int, str]]:
    """Returns candidate_id -> (score, pair_count, reason_label)."""
    user_pair_counts: Counter[str] = Counter()
    user_freq: Counter[str] = Counter()
    user_hour_freq: Counter[str] = Counter()
    global_pair_counts: Counter[str] = Counter()

    for record in history:
        mset = set(record.merchant_ids)
        has_anchor = bool(mset & anchor_ids)
        if record.user_id == user_id:
            for mid in mset:
                user_freq[mid] += 1
                if hour_of_day is not None and abs(record.hour_of_day - hour_of_day) <= 2:
                    user_hour_freq[mid] += 1
            if has_anchor:
                for mid in mset - anchor_ids:
                    user_pair_counts[mid] += 1
        elif has_anchor:
            for mid in mset - anchor_ids:
                global_pair_counts[mid] += 1

    all_candidates = set(user_pair_counts) | set(user_freq) | set(global_pair_counts)
    all_candidates -= anchor_ids

    results: dict[str, tuple[float, int, str]] = {}
    for cid in all_candidates:
        u_pair = user_pair_counts[cid]
        u_freq = user_freq[cid]
        u_hour = user_hour_freq[cid]
        g_pair = global_pair_counts[cid]

        score = 3.5 * u_pair + 1.2 * u_freq + 0.8 * u_hour + 0.7 * g_pair
        if u_pair > 0:
            reason = f"Часто заказываете вместе ({u_pair} раз)"
        elif u_freq > 0:
            reason = f"Из ваших частых заказов ({u_freq} раз)"
        else:
            reason = f"Популярная пара у других ({g_pair} раз)"
        results[cid] = (round(score, 2), u_pair, reason)
    return results


def recommend_bundle_addons(
    request: RecommendationRequest,
    merchants: dict[str, Merchant],
    couriers: list[Courier],
    history: list[OrderRecord],
    opportunity_log: list[MissedOpportunity],
    config: ServiceConfig = DEFAULT_CONFIG,
) -> RecommendationResponse:
    """Ranks personalized habit add-ons that fit the route detour & freshness SLA.

    Unfeasible favorites are logged as expansion signals (missed bundle opportunities).
    """
    anchors: list[Merchant] = []
    for mid in request.anchor_merchant_ids:
        merchant = merchants.get(mid)
        if merchant is None:
            raise KeyError(f"Unknown anchor merchant: {mid}")
        anchors.append(merchant)

    window_remaining = max(0.0, round(config.post_checkout_window_min - request.minutes_since_checkout, 2))
    window_open = window_remaining > 0.0

    # Baseline ETA for current anchor set before adding another stop.
    anchor_plan = plan_bundle(anchors, couriers, request.customer_location, request.constraints, config)
    anchor_eta = anchor_plan.eta_min or 0.0

    scores = _compute_habit_scores(
        user_id=request.user_id,
        anchor_ids={m.id for m in anchors},
        history=history,
        hour_of_day=request.hour_of_day,
    )

    ranked_ids = sorted(scores.keys(), key=lambda cid: scores[cid][0], reverse=True)
    # Include nearby open merchants as cold-start discovery fallback if history is sparse.
    if len(ranked_ids) < request.limit:
        for cid, merchant in merchants.items():
            if cid in {m.id for m in anchors} or cid in scores or not merchant.is_open:
                continue
            ranked_ids.append(cid)
            scores[cid] = (0.1, 0, "Рядом по пути курьера")

    recommendations: list[RecommendedMerchant] = []
    missed_habits: list[MissedHabitMerchant] = []

    for cid in ranked_ids:
        candidate = merchants.get(cid)
        if candidate is None or not candidate.is_open:
            continue
        habit_score, pair_count, reason = scores[cid]
        dist_from_anchor = urban_distance_km(anchors[0].location, candidate.location, config)

        plan = plan_bundle(
            anchors + [candidate],
            couriers,
            request.customer_location,
            request.constraints,
            config,
        )

        if plan.feasible and plan.eta_min is not None and plan.detour_min is not None:
            eta_delta = round(max(0.0, plan.eta_min - anchor_eta), 2)
            free_eligible = window_open
            if free_eligible:
                prompt = (
                    f"Добавить {candidate.name}? Курьер заберёт по пути бесплатно "
                    f"(+{eta_delta:.1f} мин к доставке)."
                )
            else:
                prompt = (
                    f"Окно бесплатного дозаказа ({config.post_checkout_window_min:.0f} мин) закрыто, "
                    f"но {candidate.name} можно заказать отдельно."
                )
            if len(recommendations) < request.limit:
                recommendations.append(
                    RecommendedMerchant(
                        merchant_id=candidate.id,
                        merchant_name=candidate.name,
                        brand=candidate.brand,
                        category=candidate.category,
                        reason=reason,
                        prompt_text=prompt,
                        habit_score=habit_score,
                        pair_count=pair_count,
                        free_delivery_eligible=free_eligible,
                        detour_min=plan.detour_min,
                        eta_min=plan.eta_min,
                        eta_delta_min=eta_delta,
                        assigned_courier_id=plan.courier_id,
                        pickup_sequence=plan.pickup_sequence,
                    )
                )
        elif habit_score >= 1.0:
            # Record meaningful missed habits to power brand/dark-kitchen expansion analytics.
            corridor_point = midpoint([anchors[0].location, request.customer_location])
            opportunity_log.append(
                MissedOpportunity(
                    id=f"opp_{uuid4().hex[:10]}",
                    user_id=request.user_id,
                    anchor_merchant_ids=[m.id for m in anchors],
                    missed_merchant_id=candidate.id,
                    missed_brand=candidate.brand,
                    corridor_point=corridor_point,
                    distance_from_anchor_km=round(dist_from_anchor, 2),
                    rejection_reasons=plan.rejection_reasons,
                )
            )
            missed_habits.append(
                MissedHabitMerchant(
                    merchant_id=candidate.id,
                    merchant_name=candidate.name,
                    brand=candidate.brand,
                    habit_score=habit_score,
                    pair_count=pair_count,
                    rejection_reasons=plan.rejection_reasons,
                    distance_from_anchor_km=round(dist_from_anchor, 2),
                )
            )

    return RecommendationResponse(
        user_id=request.user_id,
        anchor_merchant_ids=[m.id for m in anchors],
        post_checkout_window_open=window_open,
        window_remaining_min=window_remaining,
        recommendations=recommendations,
        missed_habits=missed_habits,
    )


def build_expansion_analytics(opportunity_log: list[MissedOpportunity]) -> ExpansionAnalyticsResponse:
    """Aggregates missed habit pairs into actionable merchant-expansion corridor signals."""
    grouped: dict[tuple[str, str, str], list[MissedOpportunity]] = defaultdict(list)
    for opp in opportunity_log:
        anchor_key = opp.anchor_merchant_ids[0] if opp.anchor_merchant_ids else "unknown"
        grouped[(anchor_key, opp.missed_merchant_id, opp.missed_brand)].append(opp)

    signals: list[ExpansionSignal] = []
    for (anchor_id, missed_id, missed_brand), items in grouped.items():
        reason_counts: Counter[str] = Counter()
        for item in items:
            for r in item.rejection_reasons:
                reason_counts[r] += 1
        top_reason = reason_counts.most_common(1)[0][0] if reason_counts else "unknown"
        avg_dist = round(sum(i.distance_from_anchor_km for i in items) / len(items), 2)
        suggested = midpoint([i.corridor_point for i in items])
        signals.append(
            ExpansionSignal(
                anchor_merchant_id=anchor_id,
                missed_merchant_id=missed_id,
                missed_brand=missed_brand,
                missed_count=len(items),
                avg_distance_from_anchor_km=avg_dist,
                suggested_location=GeoPoint(lat=round(suggested.lat, 5), lon=round(suggested.lon, 5)),
                top_rejection_reason=top_reason,
                recommendation=(
                    f"Открыть мини-точку/дарк-китчен «{missed_brand}» рядом с коридором "
                    f"от «{anchor_id}» ({avg_dist} км до текущей точки; {len(items)} упущ. бандлов)."
                ),
            )
        )

    signals.sort(key=lambda s: s.missed_count, reverse=True)
    return ExpansionAnalyticsResponse(
        total_missed_opportunities=len(opportunity_log),
        signals=signals,
    )
