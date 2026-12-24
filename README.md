# AI Cafe Manager

A local-first cafe operations prototype with anonymous entrance counting, optional seating-zone estimates, POS import and financial summaries, an owner/location workspace, Arabic/French UI, phone-sized layouts, and a locally grounded AI assistant.

## Requirements

- Python 3.10 or later
- Node.js 20.9 or later and npm
- A local camera connected to the machine running the counter
- The included `yolo11n.pt` model file

Create and activate a virtual environment, then install the dependencies:

```powershell
python -m venv venv
.\venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
```

## Run the dashboard

Start the local API in one terminal from the project root:

```powershell
python -m backend.server
```

In a second terminal:

```powershell
Set-Location dashboard-ui
npm install
npm run dev
```

Open `http://localhost:3000` for the dashboard. The Next.js app proxies API requests to the local backend at `127.0.0.1:8000`. Use the language selector to switch between Arabic (RTL) and French.

### Dashboard navigation and data flow

The dashboard uses stable paths under `/dashboard`: **Overview**; **Operations** (Customer Traffic, Seating, Sales, Finance); **Smart Tools** (AI Sales Monitor, AI Assistant, Alerts); **Management** (Cameras, Locations, Reports, Settings); and **Platform** (AI Usage & Billing, Platform Admin). Entry history is part of Customer Traffic, and calibration is part of Camera Management. Existing `#page` links are redirected to their matching paths.

The Next.js shell owns navigation and shared cafe state. Focused hooks load traffic, finance, sales, occupancy, alerts, locations/profile, and cameras. The overview only formats revenue, traffic, occupancy, alerts, product sales, and camera status when the corresponding source has real data; missing sources are shown as empty states rather than zero-valued reports. Comparisons are omitted unless compatible history is available.

The Python API keeps `backend/server.py` as the local request dispatcher. Authentication endpoints and login throttling are isolated in `backend/auth_routes.py`; alerts and onboarding/settings endpoints are handled by `backend/alerts_routes.py` and `backend/onboarding_routes.py`; camera reads are handled by `backend/camera_routes.py`; traffic, occupancy and finance/sales report endpoints are handled by `backend/report_routes.py`; POS/product/camera-sale writes, cash reconciliation, and manual occupancy updates are handled by `backend/sales_routes.py`, `backend/finance_routes.py`, and `backend/occupancy_routes.py`; AI usage reads are handled by `backend/ai_usage_routes.py`. AI provider/sales logic lives in `backend/ai_provider.py` and `backend/ai_sales.py`; persistence is split across `database/` domain modules for POS, sales, cameras, occupancy, alerts, onboarding and AI usage, with report builders in `reports/`. SQLite remains on the cafe PC. The camera worker reads configured sources locally through the shared video-source adapter, sends status/events to the local API, and the dashboard reads those persisted results through the same API. Preview frames are temporary; raw video is not saved by default.

- `GET /api/health`
- `GET /api/summary?date=YYYY-MM-DD`
- `GET /api/occupancy`
- `POST /api/occupancy` with `{"occupancy": 4, "note": "Manual count"}`
- `GET /api/events?limit=20`

The API origin is configurable with the `CAFE_API_URL` environment variable. It must be an HTTP(S) origin with no path; when unset, it defaults to `http://127.0.0.1:8000`. The Python API is still intended to run locally alongside the cafe computer.

### Phone access on a private network

The normal `npm run dev` and `npm start` commands bind the dashboard to `127.0.0.1`. To allow a phone to reach it, first configure the password gate below, then use a private VPN such as Tailscale and HTTPS forwarding to port 3000. Start the dashboard with `npm run dev:phone` (development) or `npm run build; npm run start:phone` (production). Those phone scripts expose the dashboard on the network, so use them only behind the private HTTPS VPN. The backend remains on `127.0.0.1`; do not bind it to the Wi-Fi network or expose it directly.

Set these Windows user environment variables before starting the Python API:

- `CAFE_AUTH_PASSWORD`: a strong shared cafe password of at least 12 characters.
- `CAFE_SESSION_SECRET`: a randomly generated secret with at least 32 characters.
- `CAFE_COOKIE_SECURE`: leave unset (defaults to `true`) when using HTTPS.

The login is a shared password for this local prototype, not individual staff accounts or roles. Login sessions expire after 12 hours. Never set `CAFE_COOKIE_SECURE=false` on a network or expose this dashboard over plain HTTP. If either auth variable is missing or too weak, the server reports a configuration error. The API itself continues to listen only on localhost.

## First-time owner onboarding

The first visit opens a resumable seven-step setup for the owner profile, cafe details, capacity and locations, cameras, POS/catalog, AI features, and a final review. Progress and cafe preferences are stored in SQLite. Existing cafes and locations are reused; onboarding updates their names/settings and only adds locations, never removing existing locations or source data. Use **Save and continue later** to open the dashboard and resume from its setup checklist, or edit the saved settings from **Settings**.

Camera calibration, POS import, product catalog import, and manual product creation use the existing dashboard flows and APIs. Camera/POS values remain empty until their sources have real data. The dedicated AI accuracy dashboard is not currently available; existing confidence and review indicators remain in the AI Sales Monitor.

Google sign-in is shown as unavailable until a separate OAuth integration is configured. That setup requires a Google Cloud OAuth client, consent-screen configuration, authorized redirect URL, secure client credentials, and account-to-cafe ownership/session handling. The local onboarding flow does not simulate Google authentication. The existing optional shared cafe password remains the only sign-in gate.

The onboarding/settings API is available at `GET /api/onboarding`, `POST /api/onboarding/select-cafe`, `POST /api/onboarding/step`, `POST /api/onboarding/complete`, and `GET`/`POST /api/settings`. `GET /api/source-readiness?location_id=...` reports whether that location has persisted camera, POS, or AI-sales data; seeded location status alone is not treated as a connected source.

## AI Sales Monitor

The dashboard includes a **Camera Management** page and an **AI Sales Monitor** page. Register entrance, seating, and sales cameras in Camera Management first; AI Sales settings and camera calibration then use those registered camera IDs. Camera sources, normalized counter regions, monitoring sessions, detection events, catalog matches, confidence, review status, and daily aggregates are stored locally in SQLite.

### USB and DVR/NVR camera setup

1. Start the API and dashboard on the cafe PC.
2. Open **Camera Management** and add a camera. Choose USB and enter its USB device index, or choose DVR/NVR and enter the recorder name, channel number, and an authorized RTSP/RTSPS URL supplied for that exact recorder/channel.
3. Use **Test preview** to check that the local PC can receive a frame. Recorder URL formats, channel numbering, authentication, and codecs vary by hardware; do not assume one vendor's URL works for another.
4. Assign a purpose, save, then open calibration to draw entrance lines, seating polygons, or an AI Sales counter region. Calibrations are saved per logical camera ID and use normalized frame coordinates.
5. From the project root, start the single local worker:

```powershell
python -m computer_vision.camera_worker --api-url http://127.0.0.1:8000
```

The worker loads all enabled camera sources from the local database, shares capture handles for identical sources, reconnects with bounded backoff, and reports connection status and last-frame time to the dashboard. If API password authentication is enabled, start the worker in an environment where `CAFE_AUTH_PASSWORD` is set. Editing source, purpose, or enablement requires restarting the worker; calibration changes are picked up while it is running.

The worker sends temporary snapshots for dashboard preview but does not store raw video or perform face recognition. Entrance counts use local person tracking and crossing logic; seating occupancy uses the configured seating zones. AI Sales uses local motion/crossing detection and sends only the relevant counter-region frame to the existing budget-controlled AI endpoint, rather than calling a paid model for every frame.

The camera card reports **Connected**, **Reconnecting**, **Offline**, or **Restart required** and shows the most recent frame when available. If no preview arrives, verify that the camera/recorder is powered on, the channel is enabled, the cafe PC can reach the recorder, credentials and RTSP path are correct, and the stream's codec is supported by this installation's OpenCV/FFmpeg build. Some recorder firmware or codecs may require a compatible local FFmpeg/OpenCV build; use the preview test to identify unsupported or unreachable streams before saving them.

AI Sales classification uses the same budgeted provider integration described in **Paid AI provider** and **Monthly AI usage and spending controls**. It sends the active product catalog, camera ID, timestamp, relevant observations, and a counter-region image after a detected crossing. Unknown or uncertain matches remain available for manual review. Image requests are blocked until a vision model and its image pricing are explicitly configured.

AI sales processing reads only the most recent observations needed for deduplication. Daily totals are updated incrementally when events are saved or reviewed, without scanning every event from the selected day.

Each camera request carries a unique transaction ID. The database suppresses only an exact repeated transaction ID; a separate transaction of the same product within 12 seconds remains a separate sale. The LLM can identify a repeated observation by returning `duplicate_of_transaction_id` from the recent-observation list.

Provide the complete initial catalog through the dashboard's JSON import. The JSON must contain the current complete list:

```json
{
  "products": [
    {
      "id": "<product-id>",
      "name": "<product-name>",
      "category": "<category>",
      "price_cents": 0,
      "active": true,
      "reference_images": []
    }
  ]
}
```

Replace `0` with the actual integer minor-unit price for the product.

The dashboard uses MAD (DH) by default. Existing POS data is shown as confirmed sales only when POS records exist for the selected date. Otherwise the monitor labels revenue as estimated.

Existing integration notes:

- The preview is a periodically refreshed snapshot, not a browser live-video stream.
- Counter crossing direction depends on the camera-specific calibration. Calibrate against the real camera view.
- POS records currently have no product-level item mapping, so daily POS sales are reconciled at the order-count level rather than by product.

### Paid AI provider

Chat, AI Sales product filtering, and AI Sales Monitor classification use the same budgeted provider adapter. It supports DeepSeek and OpenRouter. Set these server-side Windows user environment variables before starting the API. DeepSeek remains the default provider:

- DeepSeek: `CAFE_LLM_PROVIDER=deepseek`, `CAFE_DEEPSEEK_API_KEY`, and `CAFE_DEEPSEEK_MODEL`.
- OpenRouter: `CAFE_LLM_PROVIDER=openrouter`, `CAFE_OPENROUTER_API_KEY`, and `CAFE_OPENROUTER_MODEL`. Use the exact model ID shown by OpenRouter (including its provider prefix, such as `provider/model`).
- For either provider, an optional `CAFE_DEEPSEEK_VISION_MODEL` or `CAFE_OPENROUTER_VISION_MODEL` selects a separately priced, vision-capable model for camera images. Image requests are blocked until its model and dated image pricing are configured.
- `CAFE_LLM_MAX_INPUT_TOKENS`: optional positive input limit; defaults to 16,000. The preflight uses a conservative UTF-8 byte upper bound. The legacy `CAFE_DEEPSEEK_MAX_INPUT_TOKENS` remains a fallback.

The DeepSeek endpoint is `https://api.deepseek.com/chat/completions`; OpenRouter uses `https://openrouter.ai/api/v1/chat/completions`. A key from one provider cannot authenticate with the other. Keep keys on the API server; never put them in dashboard code or send them to the browser. After changing provider or key/model environment variables, restart the API process.

The current chat context is limited to the selected location's available daily customer, finance, and operations reports, seating snapshots, and recent anonymous crossings. Reports and other non-AI dashboard features continue to work if paid AI is not configured or is paused. No Ollama fallback is used by these paid features.

### Monthly AI usage and spending controls

Open **AI Usage & Billing** after logging in. The page shows the current cafe's allowance, spent and reserved amounts, usable balance, progress, spending by feature and location, daily spending, projection, and request ledger. The ledger distinguishes usage estimates from provider-reported invoice amounts; a missing provider report is not shown as zero. Cafe owners can view usage but cannot change allowances.

The platform administrator must set these API environment variables:

- `CAFE_PLATFORM_ADMIN_PASSWORD`: separate strong password (at least 12 characters) for budget/pricing administration.
- `CAFE_SESSION_SECRET`: random secret of at least 32 characters, also used to sign the separate admin session.
- The API key and text model for the selected provider above.

As platform administrator, sign in on the AI Usage & Billing page and configure:

1. **Platform budget** — monthly cap, platform currency, period start day, budget safety reserve, and FX reserve.
2. **Cafe budget** — plan name, retainer, monthly allowance, cafe billing currency, period start day, safety reserve, and daily chat request limit. This also records an audited budget change. Only the platform administrator can increase allowances.
3. **Dated model pricing** — add a row for each exact configured provider/model ID and effective date. The pricing form shows the active provider; for OpenRouter, enter the exact configured OpenRouter model ID. Enter input/output rates per million tokens, currency, maximum output tokens, and (for vision) image rate per request and maximum image tokens. The rates are manually maintained and must match the provider's published prices; an unknown model price blocks requests rather than guessing.
4. **Dated currency rates** — add the required conversion rates from the provider billing currency to each cafe currency and the platform currency. Currency conversions use the rate effective on the request date, plus the platform FX reserve.

Amounts in budget forms use currency units with up to six decimal places. Billing periods follow calendar months from the configured start day (1–28); usage is attributed using the cafe time zone. The default cafe safety reserve is 10%, and chat is limited to 100 requests per cafe per day unless the administrator changes it.

Each paid call reserves its conservative maximum cost atomically before contacting the selected provider. Successful responses reconcile against returned token usage. Timeouts, malformed provider responses, missing token usage, or missing effective FX rates keep a reservation held for review; they are not silently released. Use the admin's open-request reconciliation form or upload UTF-8 CSV with `request_id,actual_cost,currency` and optional `input_tokens,output_tokens,provider_request_id`. Provider billing exports are not fetched automatically; the administrator compares/imports them manually.

At 70% of usable budget the dashboard shows a warning. At 90%, optional AI Sales processing is throttled and left for manual review. At the usable limit, paid AI calls are paused until the next period or an administrator-approved allowance increase. No credits are purchased automatically. Daily chat caps, model pricing, and both cafe and platform caps are enforced in the backend, including concurrent requests.

Useful endpoints include `GET /api/ai-usage?location_id=main`, `GET /api/ai-usage/admin`, and the admin-only `POST /api/ai-usage/admin/cafe-budget`, `/platform-budget`, `/model-pricing`, `/fx-rate`, `/reconcile`, and `/reconcile/import`. Admin endpoints require the separate signed platform-admin session.

The **Admin Dashboard** uses live cafe, allowance, platform-spending, remaining-budget, warning, and per-cafe usage data from the local API. It does not display fabricated users, location counts, or unprovided daily/monthly/feature histories. Individual user reporting and those additional aggregates remain unavailable until the app has an account system and corresponding admin API data.

## POS import and financial reports

The local API accepts normalized POS batches at `POST /api/pos/import`, and serves daily finance and service summaries at `GET /api/finance?date=YYYY-MM-DD&location_id=main` and `GET /api/operations?date=YYYY-MM-DD&location_id=main`. Cash counts are saved through `POST /api/cash-reconciliation`. The dashboard can upload a JSON batch and reconcile a cash drawer. Batch records are matched by location, POS source, and external ID, so importing the same records again updates them instead of duplicating them. The same POS source and external ID can be used by different cafe locations without overwriting one another. Include `location_id` to associate records with a non-default location. One batch can contain at most 1000 records.

Amounts are integer minor units with two decimal places (for example, `12345` means `123.45` in the cafe's currency). Confirm that the cafe's currency has two decimal places before using live POS data; the current import format does not yet carry a currency code.

Example request body:

```json
{
  "source": "my-pos",
  "orders": [
    {
      "external_id": "order-1001",
      "status": "completed",
      "opened_at": "2026-03-05T08:00:00+00:00",
      "completed_at": "2026-03-05T08:24:00+00:00",
      "table_id": "A1",
      "staff_id": "staff-17",
      "subtotal_cents": 10000,
      "discount_cents": 500,
      "tax_cents": 760,
      "total_cents": 10260
    }
  ],
  "payments": [
    {
      "external_id": "payment-2001",
      "order_id": "order-1001",
      "method": "cash",
      "status": "captured",
      "amount_cents": 10260,
      "paid_at": "2026-03-05T08:24:00+00:00"
    }
  ],
  "refunds": []
}
```

Order statuses are `open`, `completed`, `canceled`, or `voided`; payment statuses are `pending`, `captured`, or `voided`; refund statuses are `pending`, `completed`, or `voided`. Completed refunds cannot exceed their captured payment. Cash reconciliation uses the latest recorded opening float and counted cash for the selected date, and flags any difference against captured cash payments minus refunds. The operations report computes average service time, peak order hour, completed orders by table, and (when `staff_id` is present) orders and average service time by staff.

For a safe synthetic walkthrough, upload [demo_pos_batch.json](./samples/demo_pos_batch.json) from the dashboard. It contains invented data for 2026-12-21; select that date in the dashboard to see its financial and operational reports. It imports into the currently selected location and does not connect to a real POS.

## Automatic alerts

Open **Alerts** in the dashboard sidebar to review active, acknowledged, and resolved issues. The page shows severity, time, location, an explanation, a suggested action, and a link to the related dashboard area. A badge counts active alerts; alerts refresh with the dashboard's normal 30-second refresh. Acknowledge an active alert to mark it as seen without resolving the underlying condition.

Thresholds are saved per location in the Alerts page. Defaults are a same-day POS net-sales vs. AI estimated-revenue difference of at least **20% and 5,000 cents**, any nonzero cash discrepancy, and a **90-second** camera heartbeat timeout. Sales alerts are skipped unless both datasets contain usable sales records; the app has no product-level POS mapping, so it compares amounts only. Missing POS, AI, or occupancy data is never interpreted as zero. Cafe capacity is unset by default; enter the real capacity to enable occupancy alerts. Camera alerts apply only while the AI sales monitor is active.

The system also raises review alerts for unknown AI-detected products. Sales, cash, and occupancy alerts resolve when their comparable data returns within configured limits; camera alerts resolve when heartbeats resume or monitoring is paused; unknown-product alerts resolve after review. Resolved alerts remain available in the history filter.

The local API provides:

- `GET /api/alerts?location_id=main&date=YYYY-MM-DD` (optional `status` and `severity` filters)
- `GET /api/alerts/settings?location_id=main`
- `POST /api/alerts/settings` with `{"location_id":"main","settings":{"sales_difference_percent":20,"sales_difference_cents":5000,"cash_discrepancy_cents":0,"camera_heartbeat_timeout_seconds":90,"occupancy_capacity":40}}`
- `POST /api/alerts/{alert_id}/acknowledge` with `{"location_id":"main"}`

## Run customer counting

In another terminal, from the project root:

```powershell
python -m computer_vision.customer_counter
```

Useful options:

```powershell
python -m computer_vision.customer_counter --camera 1 --line-x 0.55 --enter-direction right-to-left
python -m computer_vision.customer_counter --no-display
```

`--line-x` positions the vertical entrance line as a fraction of the camera frame width. `--enter-direction` configures which way across that line counts as an entry. Use the dashboard's headcount control to reconcile occupancy after opening or whenever the camera's count needs correction.

### Seating zones

The counter can estimate people in seating polygons when a camera covers the tables. Copy `computer_vision\zones.example.json` to `computer_vision\zones.json`, edit each polygon to fit the actual camera frame using normalized `[x, y]` coordinates from 0 to 1, and run:

```powershell
python -m computer_vision.customer_counter --zones computer_vision\zones.json
```

The camera counter stores only the latest per-zone counts and timestamps; it does not save images. Use `--location-id` to associate it with a registered non-default location. The example polygons are placeholders and must be calibrated against the real camera view. Overlapping polygons can count the same person in multiple zones.

The SQLite database is stored at `database/cafe.db` regardless of the current working directory. Legacy crossing events are preserved and migrated when the app starts. Reports use the computer's local date and time.

## Owner workspace prototype

The dashboard's Owner workspace can create cafes and locations, show location-scoped reports, and switch demo plans. Use the location selector to switch the customer, finance, operations, and camera-zone views. The local API provides `GET /api/owner/overview?date=YYYY-MM-DD`, `GET /api/locations`, `POST /api/cafes`, `POST /api/locations`, and `POST /api/cafes/{cafe_id}/plan`. POS imports, camera events, occupancy, and cash reconciliation are scoped to a `location_id`. New cafes and locations remain marked `not_connected` until a data source is configured. Subscription plans are demo records; no checkout, billing, account login, or payment processing is connected.

## Integration and production boundaries

Service duration and completed orders by table/staff are calculated from imported POS timestamps, table IDs, and optional staff IDs. These summaries are only as accurate as the POS export. No provider-specific POS connector has been selected; the normalized import is a replaceable foundation.

The owner workspace is a local multi-cafe prototype, not a tenant-secure SaaS. Shared-password authentication is only a local access gate; tenant-isolated hosted storage, subscription checkout, payment processing, a POS vendor connector, and remote camera agents are not connected. Do not expose the local API publicly. Select the POS, camera hardware/layout, identity provider, database host, and billing provider before production deployment.

The [Square UI Dashboard 4 template](https://github.com/zerostaticthemes/square-ui/tree/master/templates-baseui/dashboard-4) is integrated and adapted for cafe data. Its license permits end-product integration but prohibits making the template or derivative source available in any repository. The workspace ignore rule prevents accidentally adding `dashboard-ui` source to a future repository; do not publish it.

## Tests

Run the database, report, API, and line-crossing tests without camera hardware:

```powershell
python -m unittest discover -s tests -v
```
