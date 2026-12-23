import { expect, test } from "@playwright/test";

const snapshot = {
  generated_at: 1766515200,
  account: {
    balance: 2982.39,
    equity: 3010.12,
    floating_pnl: 27.73,
    currency: "GBP",
    mode: "Demo",
    server: "MetaQuotes-Demo",
    login_masked: "••••5372",
  },
  market: {
    symbol: "XAUUSD",
    price: 3618.42,
    bid: 3618.34,
    ask: 3618.57,
    spread_points: 23,
    spread_price: 0.23,
    direction: "RANGING",
    session: "NEW_YORK",
    as_of: 1766515200,
  },
  chart: {
    timeframe: "M5",
    candles: [
      { time: 1766512200, open: 3610, high: 3614, low: 3608, close: 3612, spread_points: 23 },
      { time: 1766512500, open: 3612, high: 3617, low: 3611, close: 3615, spread_points: 23 },
      { time: 1766512800, open: 3615, high: 3620, low: 3613, close: 3618, spread_points: 23 },
    ],
  },
  intelligence: {
    higher_timeframe_levels: 4,
    timeframes: [
      { timeframe: "H1", direction: "BULLISH", latest_close: 3618.42, atr: 13.15, volatility: "NORMAL", structure_events: 3, sweeps: 1, open_fvgs: 2, health: "RELIABLE", candle_count: 500, missing_candles: 0 },
    ],
  },
  signals: [
    {
      symbol: "XAUUSD",
      direction: "BULLISH",
      score: 82,
      entry: 3618.42,
      stop_loss: 3604,
      take_profit: 3670,
      risk_reward: 4,
      session: "NEW_YORK",
      confirmations: ["BOS", "H1_BULLISH"],
      risk_status: "approved",
      risk_reasons: [],
      lot_size: 0.01,
      approval_key: "approval:test",
      icc_phase: "ACCUMULATION",
      amd_phase: "DISPLACEMENT",
      entry_model: "Bullish breakout",
    },
  ],
  strategy_rejections: [],
  pending_approvals: [
    {
      event_key: "approval:test",
      event_type: "approval_request",
      event_time: 1766515200,
      symbol: "XAUUSD",
      direction: "BULLISH",
      status: "pending_approval",
      score: 82,
      volume: 0.01,
      entry: 3618.42,
      stop_loss: 3604,
      take_profit: 3670,
      risk_amount: 7.45,
      details: {},
    },
  ],
  reconciliation: { pending_dispatches: 0, pending_keys: [], protection_alerts: [] },
  news: { allow_new_entries: true, reasons: [], blocking_events: [], calendar_available: true, calendar_reliable: true, fetched_at: 1766515200 },
  positions: [],
  history: [],
  journal: [],
  performance: { closed_trades: 0, wins: 0, losses: 0, breakeven: 0, realized_pnl: 0, win_rate: 0, profit_factor: null, maximum_drawdown: 0, history_source: "Local journal" },
  risk: { daily_realized_pnl: 0, weekly_realized_pnl: 0, daily_limit: 14.91, weekly_limit: 44.74, daily_usage: 0, weekly_usage: 0, risk_per_trade: 0.0025, max_positions: 1, open_positions: 0, max_trades_per_day: 2, trades_today: 0, consecutive_losses: 0 },
  ai: {
    provider: "none",
    configured_provider: "none",
    available: false,
    message: "External AI is disabled.",
    advisory: { symbol: "XAUUSD", generated_at: 1766515200, health_ok: true, deployment_ready: false, disclaimer: "Advisory only: never places orders, never overrides risk and never invents data.", notes: [] },
  },
  forward: { symbol: "XAUUSD", recorded_decisions: 0, skipped_decisions: 0, pending: 0, cancelled: 0, closed: 0, net_profit: 0, expectancy: 0, win_rate: 0, profit_factor: null, maximum_drawdown: 0, max_consecutive_losses: 0, total_commission: 0, total_slippage: 0, total_spread: 0, total_swap: 0, span_days: 0, evidence_sufficient: false, deployment_ready: false, notes: ["Evidence is insufficient."] },
  connection: { connected: true, server: "MetaQuotes-Demo", mode: "Demo", login_masked: "••••5372", orders_permitted: false, operating_mode: "ANALYSIS_ONLY", requested_mode: "ANALYSIS_ONLY", mode_blockers: [] },
  logs: ["INFO: dashboard snapshot verified"],
  settings: { symbol: "XAUUSD", trading_mode: "ANALYSIS_ONLY", requested_mode: "ANALYSIS_ONLY", risk_per_trade: 0.0025, max_daily_loss: 0.005, max_weekly_loss: 0.015, max_spread_points: 20, allowed_sessions: ["LONDON", "NEW_YORK"], ai_provider: "none" },
  emergency_stop: { active: false, reason: "", updated_at: 0 },
};

async function mockDashboard(page: import("@playwright/test").Page) {
  await page.route("**/api/auth/status", (route) =>
    route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify({ configured: false, authenticated: false }) }),
  );
  await page.route("**/api/dashboard", (route) =>
    route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify(snapshot) }),
  );
}

test("renders verified overview and approval controls", async ({ page }) => {
  await mockDashboard(page);
  await page.goto("/");

  await expect(page.getByText("Account balance")).toBeVisible();
  await expect(page.getByText("£2,982.39")).toBeVisible();
  await expect(page.getByRole("heading", { name: "Live XAUUSD chart" })).toBeVisible();
  await expect(page.getByRole("heading", { name: "ICC & AMD analysis" })).toBeVisible();
  await expect(page.getByText("DISPLACEMENT", { exact: true })).toBeVisible();
  await expect(page.getByRole("button", { name: "Approve", exact: true })).toBeVisible();
  await expect(page.getByRole("button", { name: "Reject", exact: true })).toBeVisible();
});

test("mobile menu navigates and emergency dialog cancels", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await mockDashboard(page);
  await page.goto("/");

  await page.getByRole("button", { name: "Menu" }).click();
  await expect(page.getByRole("navigation", { name: "Mobile navigation" })).toBeVisible();
  await page.getByRole("navigation", { name: "Mobile navigation" }).getByRole("link", { name: "Emergency shutdown" }).click();

  await page.getByRole("button", { name: "Activate emergency shutdown" }).click();
  await expect(page.getByRole("dialog")).toBeVisible();
  await page.getByRole("button", { name: "Cancel", exact: true }).click();
  await expect(page.getByRole("dialog")).not.toBeVisible();
});
