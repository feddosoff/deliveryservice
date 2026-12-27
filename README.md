# Food Bundle Dispatch Service

[![CI](https://github.com/feddosoff/deliveryservice/actions/workflows/ci.yml/badge.svg)](https://github.com/feddosoff/deliveryservice/actions/workflows/ci.yml)
[![Python 3.12+](https://img.shields.io/badge/python-3.12%2B-blue.svg)](requirements.txt)
[![License: PolyForm Noncommercial](https://img.shields.io/badge/License-PolyForm%20NC%201.0.0-orange.svg)](LICENSE)

A **multi-pickup, single-dropoff food delivery dispatch microservice** built with **FastAPI + Pydantic v2** — synchronizing 2–3 kitchens (ire_at), enforcing freshness SLAs, recommending add-on merchants by user habits, and surfacing missed-bundle corridors as dark-kitchen expansion signals.

## Highlights
- **Multi-pickup route planner (pp/planner.py):** selects courier + stop order (1–3 pickups) respecting detour budget (max_detour_min = 7.0), freshness SLAs (max_food_wait_min + per-merchant max_freshness_min), kitchen ire_at_min synchronization, courier wait cap, and hot/cold thermal bag partitioning.
- **Habit-based recommender (pp/recommender.py):** learns frequent user merchant pairs (with global co-occurrence fallback for cold starts), offers free add-on stops inside a 10-min post-checkout window, and logs infeasible favorites as missed bundles.
- **Expansion-demand analytics (GET /analytics/expansion-signals):** aggregates missed bundles into corridor coordinates for opening new kitchens / partner merchants.
- **Full bundle lifecycle:** plan, create (409 on SLA violation), free add-merchant window, kitchen-delay replanning, and partial suborder cancellation without dropping the remaining stops.
- **Safe structured JSON logging:** logs X-Request-ID, HTTP status, duration, and body-size metadata (never secrets or tokens).

## Quick Start & Tests
`ash
pip install -r requirements.txt
uvicorn app.main:app --reload --port 8000
pytest -v   # 12 unit & API tests
`

---

## Подробное описание (RU)

Микросервис для **мультизаказа еды из 2–3 ресторанов одним курьером** с синхронизацией кухонь (`fire_at`), контролем свежести, персональными рекомендациями по привычкам пользователя и аналитикой для расширения сети точек.

## Что внутри
- **Multi-pickup планировщик** ([app/planner.py](app/planner.py)): подбирает оптимального курьера и порядок объезда 1–3 заведений с учётом:
  - бюджета крюка (`max_detour_min`, по умолчанию `7.0` мин)
  - контроля свежести (`max_food_wait_min` + индивидуальный `max_freshness_min` на точку)
  - синхронизации старта готовки (`fire_at_min`) и лимита ожидания курьера (`max_courier_wait_min`)
  - вместимости термосумки и перегородки горячее/холодное
- **Персональный рекомендатор привычек** ([app/recommender.py](app/recommender.py)):
  - находит частые пары пользователя (напр. пельмени + молочный чай `Shuyi`) и для новых пользователей опирается на глобальную совместную встречаемость;
  - в рамках окна дозаказа (`10 мин`) предлагает бесплатный забор по пути (`+X мин`);
  - если любимая точка **не** влезает в маршрут — логирует «упущенный бандл».
- **Аналитика расширения для бизнесов** (`GET /analytics/expansion-signals`): агрегирует упущенные бандлы в сигналы с рекомендуемыми координатами коридора для открытия новой точки / дарк-китчена.
- **Жизненный цикл бандла**: создание, дозаказ в окне после оплаты, пересчёт при задержке кухни и частичная отмена одного подзаказа без срыва остальных.
- **Безопасное JSON-логирование**: каждый запрос логируется с `X-Request-ID`, статусом, длительностью и метаданными размера тела (без секретов и токенов).

## Запуск локально (Windows PowerShell)
```powershell
.\.venv\Scripts\python.exe -m uvicorn app.main:app --reload --port 8000
```
Интерактивная документация OpenAPI: `http://127.0.0.1:8000/docs`

## Тесты
```powershell
.\.venv\Scripts\python.exe -m pytest -v
```

## Основные эндпоинты
- `GET /health` — статус сервиса
- `GET/POST /merchants`, `GET/POST /couriers`, `POST /history` — справочники и история заказов
- `POST /bundles/plan` — расчёт маршрута, `fire_at`, ETA и причин отказа
- `POST /bundles` — создание активного бандла (или `409` если SLA нарушен)
- `POST /bundles/{id}/add-merchant` — бесплатный дозаказ в окне `10 мин`
- `POST /bundles/{id}/suborders/{merchant_id}/delay` — пересчёт при задержке кухни
- `POST /bundles/{id}/suborders/{merchant_id}/cancel` — отмена одного подзаказа с перепланировкой
- `POST /recommendations` — персональные рекомендации по привычкам в коридоре курьера
- `GET /analytics/expansion-signals` — спрос на новые точки/дарк-китчены по пути

## Лицензия
Проект распространяется под лицензией [PolyForm Noncommercial License 1.0.0](LICENSE).

- Личное, учебное, исследовательское и некоммерческое использование разрешено.
- Для **коммерческого использования** необходимо получить отдельное разрешение/лицензию у автора ([feddosoff](https://github.com/feddosoff)).

Required Notice: Copyright 2026 feddosoff (https://github.com/feddosoff)


