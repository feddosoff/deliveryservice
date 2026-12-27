from __future__ import annotations

from app.models import BundleOrder, Courier, GeoPoint, Merchant, MissedOpportunity, OrderRecord


class InMemoryStore:
    """Thread-safe-enough single-process prototype store with realistic demo seed data."""

    def __init__(self) -> None:
        self.merchants: dict[str, Merchant] = {}
        self.couriers: dict[str, Courier] = {}
        self.history: list[OrderRecord] = []
        self.bundles: dict[str, BundleOrder] = {}
        self.opportunity_log: list[MissedOpportunity] = []
        self.seed()

    def seed(self) -> None:
        self.merchants = {
            "dumplings_main": Merchant(
                id="dumplings_main",
                name="Лавка пельменей (Ван Цзи)",
                brand="Ван Цзи",
                category="dumplings",
                location=GeoPoint(lat=31.2304, lon=121.4737),
                prep_time_min=12.0,
                temp_zone="hot",
                default_volume_units=2,
                max_freshness_min=20.0,
            ),
            "shuyi_near": Merchant(
                id="shuyi_near",
                name="Shuyi Tealicious (Наньцзин)",
                brand="Shuyi",
                category="milk_tea",
                location=GeoPoint(lat=31.2330, lon=121.4755),
                prep_time_min=6.0,
                temp_zone="cold",
                default_volume_units=1,
                max_freshness_min=25.0,
            ),
            "bakery_near": Merchant(
                id="bakery_near",
                name="Пекарня Утро",
                brand="Утро",
                category="bakery",
                location=GeoPoint(lat=31.2318, lon=121.4770),
                prep_time_min=5.0,
                temp_zone="ambient",
                default_volume_units=1,
                max_freshness_min=35.0,
            ),
            "sushi_mid": Merchant(
                id="sushi_mid",
                name="Kumo Sushi",
                brand="Kumo",
                category="sushi",
                location=GeoPoint(lat=31.2352, lon=121.4785),
                prep_time_min=14.0,
                temp_zone="cold",
                default_volume_units=2,
                max_freshness_min=22.0,
            ),
            "gelato_delicate": Merchant(
                id="gelato_delicate",
                name="Gelato Lab",
                brand="Gelato Lab",
                category="dessert",
                location=GeoPoint(lat=31.2315, lon=121.4748),
                prep_time_min=4.0,
                temp_zone="cold",
                default_volume_units=1,
                max_freshness_min=10.0,
            ),
            "shuyi_far": Merchant(
                id="shuyi_far",
                name="Shuyi Tealicious (Южный проспект)",
                brand="Shuyi",
                category="milk_tea",
                location=GeoPoint(lat=31.2020, lon=121.4950),
                prep_time_min=6.0,
                temp_zone="cold",
                default_volume_units=1,
                max_freshness_min=25.0,
            ),
            "ramen_far": Merchant(
                id="ramen_far",
                name="Ramen Club (Запад)",
                brand="Ramen Club",
                category="ramen",
                location=GeoPoint(lat=31.2360, lon=121.4340),
                prep_time_min=15.0,
                temp_zone="hot",
                default_volume_units=2,
                max_freshness_min=18.0,
            ),
        }

        self.couriers = {
            "c_ebike_near": Courier(
                id="c_ebike_near",
                name="Алексей (e-bike)",
                location=GeoPoint(lat=31.2288, lon=121.4720),
                transport="ebike",
                bag_capacity_units=8,
                has_thermal_divider=True,
                is_available=True,
            ),
            "c_bike_mid": Courier(
                id="c_bike_mid",
                name="Мария (bike)",
                location=GeoPoint(lat=31.2360, lon=121.4760),
                transport="bike",
                bag_capacity_units=6,
                has_thermal_divider=True,
                is_available=True,
            ),
            "c_walk_close": Courier(
                id="c_walk_close",
                name="Иван (walk, без перегородки)",
                location=GeoPoint(lat=31.2300, lon=121.4735),
                transport="walk",
                bag_capacity_units=3,
                has_thermal_divider=False,
                is_available=True,
            ),
            "c_ebike_far": Courier(
                id="c_ebike_far",
                name="Чэнь (e-bike, далеко)",
                location=GeoPoint(lat=31.2600, lon=121.4400),
                transport="ebike",
                bag_capacity_units=8,
                has_thermal_divider=True,
                is_available=True,
            ),
        }

        # Seed habit history: user_demo regularly pairs dumplings with Shuyi milk tea.
        self.history = [
            OrderRecord(user_id="user_demo", merchant_ids=["dumplings_main", "shuyi_near"], hour_of_day=19),
            OrderRecord(user_id="user_demo", merchant_ids=["dumplings_main", "shuyi_near"], hour_of_day=20),
            OrderRecord(user_id="user_demo", merchant_ids=["dumplings_main", "shuyi_near"], hour_of_day=13),
            OrderRecord(user_id="user_demo", merchant_ids=["dumplings_main", "shuyi_near"], hour_of_day=19),
            OrderRecord(user_id="user_demo", merchant_ids=["dumplings_main", "shuyi_near"], hour_of_day=18),
            OrderRecord(user_id="user_demo", merchant_ids=["dumplings_main", "shuyi_far"], hour_of_day=20),
            OrderRecord(user_id="user_demo", merchant_ids=["dumplings_main", "shuyi_far"], hour_of_day=19),
            OrderRecord(user_id="user_demo", merchant_ids=["dumplings_main", "bakery_near"], hour_of_day=12),
            OrderRecord(user_id="user_demo", merchant_ids=["dumplings_main", "bakery_near"], hour_of_day=19),
            OrderRecord(user_id="user_demo", merchant_ids=["shuyi_near"], hour_of_day=15),
            OrderRecord(user_id="user_demo", merchant_ids=["shuyi_near"], hour_of_day=16),
            # Other users (for cold-start global co-occurrence)
            OrderRecord(user_id="user_other_1", merchant_ids=["dumplings_main", "shuyi_near"], hour_of_day=19),
            OrderRecord(user_id="user_other_2", merchant_ids=["dumplings_main", "bakery_near"], hour_of_day=13),
            OrderRecord(user_id="user_other_3", merchant_ids=["dumplings_main", "shuyi_near"], hour_of_day=20),
        ]
        self.bundles = {}
        self.opportunity_log = []

    def reset(self) -> None:
        self.seed()
