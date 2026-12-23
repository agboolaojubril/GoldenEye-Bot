# GOLDEN EYE AI

Autonomous, conservative XAUUSD trading system built around MetaTrader 5. **Educational project in early development — no live trading is enabled.**

## Current status: Stage 15 (Delivery Sign-off) + Stage 9 robustness check

| Item | Status |
|---|---|
| Python 3.11.9 (64-bit) verified | Done |
| Git 2.56.1 verified / repo initialized | Done |
| MT5 terminal installed (`C:\Program Files\MetaTrader 5\terminal64.exe`) | Done |
| Node 26.13.0 / npm 11.20.0 verified | Done |
| Isolated `.venv` created | Done |
| Modular folder structure created | Done |
| `.env.example`, `.gitignore`, `requirements.txt` | Done |
| Configuration + logging code | Done |
| Dependencies installed and verified | Done |
| Stage 1 smoke tests | Done — 8 passed |
| MT5 connector with demo-only verification | Done |
| Account snapshot + XAUUSD symbol specification | Done |
| Live bid/ask, spread and OHLCV for D1/H4/H1/M15/M5 | Done |
| Candle/tick validation and broker-clock calibration | Done |
| Disconnection and recovery test | Done |
| Stage 2 tests | Done — 25 passed with live demo terminal |
| SQLite candle storage with idempotent upserts | Done |
| Session calendar: weekends, holidays, daily break, early closes | Done |
| Missing-candle detection and stale-data health gate | Done |
| `sync_all` across D1/H4/H1/M15/M5 into local DB | Done |
| Stage 3 tests | Done — 41 passed with live demo terminal |
| Swing points and trend direction (closed candles only) | Done |
| BOS / CHoCH with explicit break rules | Done |
| Equal highs/lows, sweeps, previous day/week levels | Done |
| FVG, displacement and origin/order blocks | Done |
| Wilder ATR, volatility regime, session behaviour | Done |
| Composed `IntelligenceReport` for all five timeframes | Done |
| Stage 4 tests | Done — 64 passed with live demo terminal |
| Rule-based buy/sell proposal engine | Done |
| Setup scoring and minimum confirmation gates | Done |
| Structured stop, target and rejection reasons | Done |
| Stage 5 unit and live integration coverage | Done |
| Independent risk veto and loss-limit checks | Done |
| Volatility-adjusted stop-distance and lot sizing | Done |
| Maximum position, trade, spread and exposure gates | Done |
| Stage 6 unit and live CLI coverage | Done |
| Order request validation (price/volume/stops/symbol/market) | Done |
| Demo execution engine with dry-run and mode safety gates | Done |
| Position readback / SL-TP presence monitoring | Done |
| `main.py --execute-dry-run` validation path (no orders) | Done |
| Stage 7 unit and live integration coverage | Done |
| Persistent SQLite strategy/risk/execution decision journal | Done |
| Idempotent import of closed MT5 position outcomes | Done |
| Win rate, profit factor, net P&L and drawdown metrics | Done |
| Stage 8 unit coverage | Done |
| Chronological historical strategy/risk simulation | Done |
| Closed-bar-only historical analysis with forming candles excluded | Done |
| Spread-aware entries/exits and conservative same-bar stop handling | Done |
| In-sample / out-of-sample performance summaries | Done |
| Stage 9 unit coverage | Done |
| Database, MT5, candle and position-protection health checks | Done |
| Persistent emergency stop with manual healthy-state reset | Done |
| Risk and execution veto while emergency stop is active | Done |
| Stage 10 unit coverage | Done |
| Local FastAPI dashboard snapshot with explicit unavailable/error states | Done |
| Responsive React dashboard for account, market, strategy, risk and journal data | Done |
| Dashboard history sync and confirmed emergency-stop control | Done |
| Dashboard frontend build and API tests | Done |
| Deterministic advisory-only market/risk/validation interpretation | Done |
| Stage 12 unit and live CLI coverage | Done — 142 passed |
| Read-only forward paper decision ledger with realistic fills and costs | Done |
| Stage 13 unit and live CLI coverage | Done — 146 passed |
| Dashboard read-only advisory notes and forward paper evidence panel | Done |
| Stage 14 API, live snapshot and frontend build coverage | Done — 147 passed |
| Aligned master risk/strategy defaults and ICC/AMD mandatory gate | Done |
| Fail-closed economic news calendar gate | Done |
| Human-approved demo execution path with idempotency and revalidation | Done |
| Execution tags, duplicate suppression, slippage checks and restart reconciliation | Done |
| Loopback dashboard authentication with fail-closed mutations | Done |
| Optional read-only external AI advisory with deterministic fallback | Done |
| Loopback desktop launcher and PyInstaller spec | Done |
| Electron Windows shell with the shared loopback backend | Done |
| Desktop and web dashboard Playwright browser coverage | Done |
| Stage 15 full verification | Done — 191 passed |

## Design rules

- Safety pipeline is one-way: **Market Data → Intelligence → Strategy → Risk → Execution → Journal**. Only Risk can authorise execution.
- Three strictly separated modes: `ANALYSIS_ONLY` (default), `DEMO_AUTONOMOUS`, `LIVE_AUTONOMOUS` (locked).
- AI is optional and advisory; it cannot trade, override risk, or invent data.
- No credentials in source. Copy `.env.example` to `.env` and fill values locally; `.env` is Git-ignored.
- SQLite for development, SQLAlchemy models so PostgreSQL is a later configuration change.
- Web and future desktop apps are read-only views + operator controls, not a second trading engine.

## Stage 4 definitions

All calculations use **confirmed candles only** — the newest forming candle is removed before analysis, so signals cannot repaint or peek at unfinished data.

- **Swing high / low:** candle `i` where its high is strictly greater than the highs of `left` candles before and `right` candles after (lows use strictly less). Defaults: `left=2`, `right=2`.
- **Trend:** `BULLISH` when the last two swing highs and swing lows are both rising; `BEARISH` when both fall; otherwise `RANGING`.
- **BOS / CHoCH:** a candle close above the latest prior swing high or below the latest prior swing low. With an established trend, a break in the same direction is BOS; against the trend is CHoCH. In `RANGING`, breaks are BOS. Each reference level can be broken only once until a new swing forms.
- **Equal highs / lows:** swing highs (or lows) whose prices cluster within a tolerance of `max(ATR × 0.10, $0.05)`, with at least two touches.
- **Liquidity sweep:** price exceeds a level but closes back through it — a high is swept when `high > level` and `close < level`; a low is swept when `low < level` and `close > level`.
- **FVG:** a three-candle gap: bullish when `low[i] > high[i-2]`, bearish when `high[i] < low[i-2]`. Marked mitigated once a later candle trades back through the gap.
- **Displacement:** candle body `≥ 1.5 × ATR` and close in the outer 25% of its range in the candle's direction.
- **Order block / origin:** the most recent opposing candle (within 5 candles) before a displacement; zone is that candle's high–low range, invalidated when a later close moves beyond the zone.
- **ATR:** Wilder smoothing with period 14: first value is the mean of the first 14 true ranges, then `ATR[i] = (ATR[i-1] × 13 + TR[i]) / 14`. Regime is LOW/NORMAL/HIGH by percentile within the last 100 values.
- **Sessions (broker server time):** Asia 00–09, London 09–14, New York 14–23, closed 23–00.

## Folder map

```
main.py              Application entry point with read-only diagnostics
config/              Settings, risk limits, strategy configuration
connection/          MT5 connector, market data, account manager, session calendar, data engine
intelligence/        Trend, structure, liquidity, FVG, displacement, order blocks, volatility, sessions, composed analyser
strategy/            Rule-based buy/sell proposal engine
ai/                  Optional interpretation and reporting (never executes)
risk/                Independent trade veto, sizing, exposure, protection
execution/           Order validation, submission, stop management, monitoring
analytics/           Trade journal, performance metrics, reports
backtesting/         Historical engine and validation splits
monitoring/          Health checks, alerts, persistent emergency stop
storage/             Database engine, ORM models, candle repository
backend/             FastAPI application, schemas, services
frontend/            React + TypeScript trading dashboard
desktop/             Loopback launcher, PyInstaller backend and Electron Windows shell
tests/               unit / integration / backtesting
data/                Local SQLite database (ignored by Git)
logs/                Rotating log files (ignored by Git)
```

`data/` and `logs/` are additions to the requested layout so generated files stay out of the repository root. `connection/market_data_engine.py`, `connection/trading_sessions.py` and `storage/candle_repository.py` were added in Stage 3 to keep retrieval, validation, calendar rules and persistence independently testable.

## Setup and verification

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
Copy-Item .env.example .env
Set-Location frontend
npm ci
Set-Location ..
.\.venv\Scripts\python.exe -m pytest tests -q
.\.venv\Scripts\python.exe main.py --check-mt5
.\.venv\Scripts\python.exe main.py --sync-market-data
.\.venv\Scripts\python.exe main.py --analyse
.\.venv\Scripts\python.exe main.py --strategy
.\.venv\Scripts\python.exe main.py --risk
.\.venv\Scripts\python.exe main.py --execute-dry-run
.\.venv\Scripts\python.exe main.py --sync-trade-history
.\.venv\Scripts\python.exe main.py --journal-summary
.\.venv\Scripts\python.exe main.py --backtest --backtest-bars 6000 --backtest-m5-bars 50000 --walk-forward --backtest-json --require-validation-pass
.\.venv\Scripts\python.exe main.py --robustness --backtest-bars 6000 --backtest-m5-bars 50000 --robustness-json
.\.venv\Scripts\python.exe main.py --advisory --advisory-json
.\.venv\Scripts\python.exe main.py --advisory-validation --backtest-bars 6000 --backtest-m5-bars 50000 --advisory-json
# Run --forward-record within 5 minutes of an H1 candle close:
.\.venv\Scripts\python.exe main.py --forward-record --forward-json
.\.venv\Scripts\python.exe main.py --forward-resolve --forward-json
.\.venv\Scripts\python.exe main.py --forward-summary --forward-json
.\.venv\Scripts\python.exe main.py --monitor-once
# Clear a latched emergency stop only after all checks pass:
.\.venv\Scripts\python.exe main.py --clear-emergency-stop
```

The MT5 terminal must be running. Leaving `MT5_LOGIN`, `MT5_PASSWORD` and `MT5_SERVER` blank attaches to the account already logged in. Supplying them requires all three together. Real accounts are always rejected unless explicit code-level opt-in is given, which is not enabled in development.

```powershell
$env:GOLDEN_EYE_RUN_MT5_TESTS = "1"
.\.venv\Scripts\python.exe -m pytest tests -q
Remove-Item Env:\GOLDEN_EYE_RUN_MT5_TESTS
```

## Local dashboard

Keep the MT5 terminal open and logged into a demo account. Start the API from the repository root in one PowerShell window:

```powershell
.\.venv\Scripts\python.exe -m uvicorn backend.api.app:app --host 127.0.0.1 --port 8000
```

In a second window, start the frontend:

```powershell
Set-Location frontend
npm run dev
```

Open the loopback URL printed by Vite (normally `http://127.0.0.1:5173`). The dashboard refreshes its verified MT5 and local SQLite snapshot every 15 seconds. Use **Sync MT5 history** to import closed trades into the local journal. The emergency shutdown control only latches the existing risk/execution veto; clearing it still requires `main.py --clear-emergency-stop` after healthy monitoring checks.

The API and development server are intentionally bound to `127.0.0.1` and reject non-loopback `Host` headers and client addresses. Generate local operator credentials with `.\.venv\Scripts\python.exe main.py --generate-dashboard-credentials` and set `DASHBOARD_USERNAME`, `DASHBOARD_PASSWORD_HASH` and `DASHBOARD_SECRET_KEY` in `.env`. When authentication is not configured, read-only dashboard access is allowed on loopback but all operator actions (approvals, reconciliation, history sync, emergency stop) are disabled. Never expose the API on a LAN or public interface.

MT5 integration tests are read-only: they verify the demo account, symbol specification, prices, candles, persistence, data health and reconnect behaviour, and place no orders.

Broker calendar rules are configurable in `.env`: `GOLDEN_EYE_BROKER_HOLIDAYS` (closed dates), `GOLDEN_EYE_DAILY_BREAK_SERVER_HOURS` (daily rollover break in broker time) and `GOLDEN_EYE_EARLY_CLOSE_DATES` (dates with an early close). They were calibrated from observed MetaQuotes-Demo data: holidays, a 23:00–00:00 server break, and early closes at 20:00 server time on US holiday eves (2026-05-25, 2026-06-19, 2026-07-03, 2026-09-07, 2026-11-26, 2026-11-27). Update them if your broker differs.

## Desktop packaging

The bundled UI can be served by the API itself and started from a single loopback launcher:

```powershell
.\.venv\Scripts\python.exe desktop\launcher.py --validate-only
.\.venv\Scripts\python.exe desktop\launcher.py --no-browser
```

`startup_validation` refuses live autonomous mode, requires demo authorization for any order-permitting mode, copies a credential-sanitized `.env` from `.env.example` when absent, and reports the effective mode, news gate, auth status and bundled UI state. The launcher binds strictly to `127.0.0.1`; origin checks now cover every request, including static UI assets.

To freeze a portable onedir bundle, build `frontend/dist` first (`npm run build`), install PyInstaller separately in `.venv` (`pip install pyinstaller==6.*`), then run `powershell -ExecutionPolicy Bypass -File desktop\build.ps1`. The spec `desktop\golden_eye.spec` bundles `desktop\launcher.py`, `frontend/dist` and `.env.example`, never credentials. In frozen mode the launcher keeps `.env` and the SQLite database in `%APPDATA%\GoldenEye` so local settings persist across runs, while serving bundled static assets from the extracted package. The verified onedir bundle is `desktop\dist\GoldenEye\GoldenEye.exe` (~13 MB): `--validate-only`, `/api/health` and `/` were tested on `127.0.0.1`. No installer signing or administrator privileges are required.

### Electron Windows application

The Electron package is a native window shell only. Web and desktop interfaces both call the same FastAPI backend and trading modules; Electron does not contain a trading engine or duplicate strategy/risk/execution code.

```powershell
# Run the web dashboard and Electron shell together during development
cd frontend
npm run dev
cd ..\desktop\electron
npm start

# Build the frontend, PyInstaller backend and unsigned NSIS installer
cd ..\..
powershell -ExecutionPolicy Bypass -File desktop\build-electron.ps1
```

The development shell starts `uvicorn backend.api.app:app` on `127.0.0.1:8000` and opens the Vite dashboard on `127.0.0.1:5173`. The packaged shell starts the bundled PyInstaller backend executable and loads the dashboard from `127.0.0.1:8000`. The installer is written to `desktop\electron\dist\GoldenEye-Setup-1.0.0.exe`.

## Development log

- **Stage 1 — 2026-12-21:** Environment inspected. Kept Python 3.11.9 (64-bit) because the MT5 package is verified on it. Project root is this folder. Virtual environment, folder tree, Git repo and foundation files created. Settings enforce `ANALYSIS_ONLY` by default and downgrade any requested trading mode unless explicit unlock gates pass. Logging writes to `logs/golden_eye.log`. Dependencies installed in `.venv`; `pip check` clean; `pytest tests -q` → 8 passed; `main.py` starts without MT5.
- **Stage 2 — 2026-12-21:** Connected read-only to the running `MetaQuotes-Demo` account (login 5060665372). Verified account mode, XAUUSD contract size 100 oz, tick size 0.01, tick value ~0.78, volume 0.01–100 step 0.01, broker spread 15 points. Live bid/ask and D1/H4/H1/M15/M5 candles validated. Broker clock runs 2 hours ahead of the PC; offsets are calibrated at connect so tick-age checks stay correct. Real accounts are blocked by `MT5Connector`. Disconnect/reconnect verified. `pytest tests -q` with integration enabled → 25 passed. No orders placed.
- **Stage 3 — 2026-12-21:** Added SQLAlchemy candle and sync-state tables, `CandleRepository` with idempotent upserts, `MarketDataEngine.sync_all`, `DataHealthReport` and `require_reliable`. Calibrated session rules against 500 historical D1/H4/H1/M15/M5 candles: weekends, holidays, daily 23:00–00:00 broker break and Thanksgiving early closes. Repeated sync inserts only new candles. Final production sync reports 0 missing candles and `reliable=True` on all five timeframes. `pytest tests -q` with integration enabled → 41 passed. No orders placed.
- **Stage 4 — 2026-12-21:** Added deterministic modules for swings, trend, BOS/CHoCH, equal levels, sweeps, prior day/week levels, FVGs, displacements, order blocks, Wilder ATR and session statistics. `IntelligenceAnalyser` composes them into `IntelligenceReport` after `require_reliable` and excludes the newest forming candle. `python main.py --analyse` on the demo account produced a report for all five timeframes. `pytest tests -q` with integration enabled → 64 passed. No orders placed.
- **Stage 5 — 2026-12-21:** Added the rule-based strategy engine, directional higher-timeframe bias, session/spread/volatility gates, setup scoring, stop/target selection and structured proposals/rejections. `main.py --strategy` evaluates the live demo report without placing orders. Unit tests for the strategy engine pass.
- **Stage 6 — 2026-12-21:** Added the independent risk engine with account/loss guards, spread and position limits, mandatory stop validation and broker-volume-aware lot sizing. `main.py --risk` evaluates strategy proposals through the risk layer without placing orders. The full suite passes with live MT5 integration tests skipped unless explicitly enabled.
- **Stage 7 — 2026-12-21:** Added `execution/` order models, broker-aware `OrderValidator`, `PositionManager` readback, and `ExecutionEngine` with hard safety gates (`orders_not_permitted_by_mode`, `dry_run_enabled`, demo authorization gate) plus MT5 `order_send` payload construction for future authorized demo runs. `main.py --execute-dry-run` runs the full strategy→risk→execution-validation path and lists open positions without sending orders. `pytest tests -q` → 77 passed, 12 skipped; with `GOLDEN_EYE_RUN_MT5_TESTS=1` → 89 passed.
- **Stage 8 — 2026-12-21:** Added a persistent SQLite event journal for strategy decisions, risk decisions, execution outcomes and position snapshots; added idempotent read-only import of closed MT5 position outcomes and summary metrics (wins/losses, net P&L, win rate, profit factor and maximum drawdown). Use `main.py --execute-dry-run` to journal a validation run, `main.py --sync-trade-history` to import broker history, and `main.py --journal-summary` to report local metrics. No orders are placed by these workflows.
- **Stage 9 — 2026-12-21 / 2026-12-22:** Rebuilt the historical backtesting engine to meet the full verification brief. It reads up to 50,000 M5 bars directly from MT5 (no database writes), derives explicit bid/ask from the live spread, applies adverse slippage (10 points per side), commissions (7.00 USD/lot round turn), overnight swaps from `SymbolSpec` (long 12.60 / short 4.60 USD/lot), broker hours and holiday/early-close calendars, and rejects gaps in M5 continuity within trading hours. Strategy and intelligence are recomputed only from closed candles; decisions enter on the next M5 bar with conservative stop-first resolution, broker stop-level and spread checks, risk-engine sizing/limits, daily UTC consecutive-loss resets via `risk/streaks.py`, and a 48-hour embargo between chronological development/validation/out-of-sample splits (50/25/25). Added purged expanding walk-forward validation and full reporting (trades, win rate, profit factor, expectancy, drawdown, average win/loss/reward-to-risk, consecutive losses, monthly/daily, session, market condition, cost attribution), plus `--backtest-m5-bars`, `--walk-forward`, `--backtest-json` and a deterministic `backtesting/validation.py` gate. The initial full-dataset run **FAILED** with negative expectancy (-3.00), 153.85 drawdown and 13 consecutive losses; diagnosis showed stops were being placed as close as 0.31 USD inside market noise. Added one structural risk guard (`minimum_stop_atr=0.5` in `config/strategy_config.py`, rejecting `stop_too_close_to_entry` when no structural stop lies outside half the setup-timeframe ATR) rather than optimizing for P&L. Full-history demo run (`--backtest-bars 6000 --backtest-m5-bars 50000 --walk-forward --require-validation-pass`): 3,751 evaluated bars, 50,000 M5 bars with 0 missing, 48 trades (20 development, 14 validation, 14 out-of-sample), overall net +94.03 / expectancy +1.96 / PF 1.44 / win rate 35.4% / max drawdown 42.04 / max consecutive losses 5 / transaction costs 17.70; walk-forward 5 folds with 5/5 positive expectancy and 5/5 drawdown-controlled. Verdict: **PASS**. Caveats: ~9 months of MetaQuotes-Demo history, 48 trades, `BULLISH_LOW` condition 0/8 (-55.17) and three negative months; this is not proof of live profitability and no execution mode was unlocked.
- **Stage 10 — 2026-12-21:** Added one-shot database, MT5, candle-health and open-position protection checks. Unhealthy critical conditions latch a persistent SQLite emergency stop. Risk approval and execution independently veto while it is active; clearing it requires a healthy monitoring run. Alerts are written to the configured console/file logger; no external notification service is configured.
- **Stage 11 — Trading dashboard:** Added a loopback-only FastAPI snapshot API and responsive React dashboard for verified MT5 account/market data, closed-candle intelligence, strategy and risk decisions, open positions, journaled history/performance, logs, settings and emergency-stop state. Data refresh is pausable; unavailable data is shown as an error rather than replaced with estimates. The UI can import closed MT5 history and activate (but not clear) the existing persistent emergency stop. It has no order execution controls.
- **Cost and split robustness — 2026-12-22:** Added `backtesting/robustness.py` and `main.py --robustness` (cached deterministic, closed-candle intelligence shared across scenarios so cost/split shocks are re-simulated honestly without recomputing identical analysis). 12 scenarios: 8 cost shocks (spread floor 30/45 points, slippage 20/35 points, commission 14 USD/lot, 3x swaps, combined stress) and 4 split layouts (baseline, 60/20/20, equal thirds + 72h embargo, 168h embargo), each re-running full Stage 9 validation and walk-forward folds. Result: **7/12 PASS, robust=False**. Passes slippage up to 35 points, 2x commission, 3x swaps and 168h embargo; drawdown stayed controlled in every scenario (worst 64.78 <= 149.12). Fails spread widening (30 and 45 points break validation-split expectancy), combined stress (net -12.95, 2/5 positive folds), and split-boundary changes (`early_out_of_sample` OOS expectancy -0.11, `equal_thirds` development expectancy -1.03). No parameters were tuned in response; the baseline PASS is spread- and split-sensitive and is not sufficient evidence for live deployment.
- **Stage 12 — AI advisory layer — 2026-12-22:** Added `ai/models.py` and `ai/advisor.py` for deterministic, read-only interpretation of verified live data (`--advisory`) and of Stage 9 validation plus robustness results (`--advisory-validation`), with `--advisory-json` output. Every report carries the disclaimer "Advisory only: never places orders, never overrides risk and never invents data." and `deployment_ready=False`. Stale/unhealthy data or an active emergency stop blocks directional interpretation; market notes cite exact closed-candle trend/ATR and observed spread, strategy notes cite concrete rejection reasons, risk notes cite exact approved lot size/risk amount or rejection counts, and validation notes cite failures and failed robustness scenarios. Live CLI verified both the blocked state (stale M5/M15, latched stop) and the healthy state after `--sync-market-data` / `--clear-emergency-stop` (H1 bearish, ATR 13.15, spread 15 points, no confirmed proposal). `pytest tests -q` with live MT5 integration enabled → 142 passed.
- **Stage 13 — forward paper evidence — 2026-12-22:** Added `forward/evidence.py` and `--forward-record`, `--forward-resolve`, `--forward-summary` (`--forward-json`) to accumulate genuine out-of-time demo evidence without placing orders. `--forward-record` requires healthy monitoring, a clear emergency stop and a fresh H1 close within 5 minutes (otherwise it idempotently records a `forward_paper_skipped` event), then evaluates closed-candle intelligence, strategy and the independent risk engine using that day's accumulated paper trades/losses, and writes a `pending` `forward_paper_trade` row to the existing SQLite journal. `--forward-resolve` fills from the first M5 bar at/after the decision close using the Stage 9 bid/ask, spread, adverse slippage, minimum R:R re-pricing and broker stop-level checks, then resolves stop-first or target using only subsequent M5 bars (48h time exit), attributing commission, spread, slippage and swap. `--forward-summary` reports closed/pending/cancelled counts, net P&L, expectancy, drawdown and cost totals, with `evidence_sufficient=False` until at least 30 closed paper trades over 14 days and `deployment_ready=False` always. Live CLI verified the stale-data block, the healthy missed-window skip, empty resolution and the insufficient-evidence summary; deterministic tests cover stop-first resolution, no pre-decision bars, wide-spread/R:R cancellation and summary gating. `pytest tests -q` with live MT5 integration enabled → 146 passed.
- **Stage 14 — dashboard advisory and forward evidence — 2026-12-22:** Replaced the placeholder "AI advisory unavailable" panel with the verified deterministic advisory notes from `AdvisoryEngine` (market, strategy and risk categories with exact evidence and blocked states) and added a read-only Forward paper evidence panel showing closed/pending/cancelled counts, net P&L, expectancy, win rate, drawdown, span, evidence gate notes and cost disclaimers. The snapshot API now exposes `ai.advisory` and `forward`; no LLM, no invented values and no order controls were added. Added a live integration test for the snapshot payload; `pytest tests -q` with live MT5 integration enabled → 147 passed; `npm run build` (`tsc -b && vite build`) clean.

- **Stage 15 — 2026-12-23:** Completed and verified the final safety and delivery slices: aligned master risk defaults (`0.25%` risk, `0.5%` daily, `1.5%` weekly, 2 trades/day, 2 consecutive losses, min 1:4 RR, min score 80), `HUMAN_APPROVED_DEMO` approval-to-execution path with idempotency and revalidation, fail-closed economic news gate, mandatory ICC/AMD state machine, client order tags/duplicate suppression/slippage checks/reconciliation with protective-order verification, loopback dashboard authentication with PBKDF2 + signed sessions and fail-closed mutations, optional read-only external AI advisory, and single-process loopback desktop packaging. `GOLDEN_EYE_RUN_MT5_TESTS=1` + `pytest -q tests` → **191 passed**, 1 deprecation warning; `npm run build`, `main.py --check-mt5`, `main.py --reconcile-executions`, dashboard API smoke, loopback launcher smoke, PyInstaller onedir build (`desktop/dist/GoldenEye/GoldenEye.exe`) and PostgreSQL 16.2 compatibility smoke all passed. Effective mode `ANALYSIS_ONLY`, `orders_permitted=False`, live journal `order_dispatch=0`, no orders placed.

## Delivery sign-off (Stage 15)

Implemented and verified through Stage 15: core foundation, read-only MT5, reliable candle persistence, deterministic intelligence, strategy, independent risk, execution validation and guarded demo dispatch, persistent journal, backtesting plus cost/split robustness, monitoring/emergency stop, loopback dashboard, deterministic and optional external AI advisory, forward paper evidence, news fail-safe, ICC/AMD state machine, human approval flow, idempotent execution/reconciliation, dashboard auth, and desktop packaging.

Verification performed on the demo environment:

- `GOLDEN_EYE_RUN_MT5_TESTS=1` + `python -m pytest -q tests`: **191 passed**, 1 deprecation warning.
- `python main.py --check-mt5`: `MetaQuotes-Demo` account verified, `XAUUSD` spread 15 points, D1/H4/H1/M15/M5 healthy, no orders placed.
- `python main.py --reconcile-executions`: `pending=0 protected=0 unprotected=0 closed=0 unreconciled=0 alerts=none`.
- Dashboard API smoke: `/api/health`, `/api/auth/status`, `/api/dashboard` → `200`; loopback origin enforced; unauthenticated approve → `503`; effective mode `ANALYSIS_ONLY`, `orders_permitted=False`, news gate `allow_new_entries=False`, live journal `order_dispatch=0`.
- `npm run build` and `python desktop/launcher.py --validate-only`: passed; live loopback launcher smoke `health=ok`, `/` → `200`.
- `desktop\build.ps1` → `desktop\dist\GoldenEye\GoldenEye.exe`: `--validate-only`, `/api/health` and `/` verified on `127.0.0.1`; frozen `.env`, SQLite DB and logs persist in `%APPDATA%\GoldenEye`.
- PostgreSQL 16.2 compatibility (ephemeral local server via `pgserver` + `psycopg`): all 4 SQLAlchemy tables created, `CandleRepository.upsert/load`, `TradeJournal.record/event_by_key` and `database_health` passed.

Safety posture: `ANALYSIS_ONLY` by default, no hardcoded credentials, no live trading, no orders sent during verification, no default dashboard password, and no remote exposure.

## Outstanding

- Stage 9 baseline **PASS** (48 trades, expectancy +1.96 after 17.70 costs, max DD 42.04, 5/5 positive walk-forward folds) but the 12-scenario cost/split robustness check is **7/12 PASS (`robust=False`)** — especially sensitive to wider spreads and split boundaries. Keep `ANALYSIS_ONLY`; do not enable autonomous order submission.
- Stage 10 monitoring, Stage 11 dashboard, Stage 12 advisory layer, Stage 13 forward paper ledger and Stage 14 read-only dashboard integration are implemented; a polished dashboard, advisory note or short forward sample does not establish profitability. Remote dashboard access and order execution controls are intentionally not enabled.
- PostgreSQL 16.2 schema/repository compatibility is verified on an ephemeral local server; SQLite remains the default local store and no persistent PostgreSQL service is configured. A PyInstaller onedir bundle is built and smoke-tested, but no signed installer has been created; rebuilding requires PyInstaller in `.venv` and `frontend/dist`.
