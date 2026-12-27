from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class ServiceConfig:
    """Operational defaults for food-delivery bundling."""

    max_bundle_size: int = 3
    max_detour_min: float = 7.0
    max_food_wait_min: float = 20.0
    max_courier_wait_min: float = 4.0
    handoff_min: float = 2.5
    city_road_factor: float = 1.25
    post_checkout_window_min: float = 10.0
    speeds_kmh: dict[str, float] = field(
        default_factory=lambda: {
            "walk": 4.8,
            "bike": 14.0,
            "ebike": 20.0,
            "car": 24.0,
        }
    )


DEFAULT_CONFIG = ServiceConfig()
