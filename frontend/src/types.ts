export interface Candle {
  time: number;
  open: number;
  high: number;
  low: number;
  close: number;
  spread_points: number;
}

export interface Position {
  ticket: number;
  symbol: string;
  direction: string;
  volume: number;
  entry: number;
  stop_loss: number;
  take_profit: number;
  floating_pnl: number;
  protected: boolean;
}

export interface JournalEvent {
  event_key: string;
  event_type: string;
  event_time: number;
  symbol: string;
  direction: string;
  status: string;
  ticket: number | null;
  score: number | null;
  volume: number | null;
  entry: number | null;
  stop_loss: number | null;
  take_profit: number | null;
  risk_amount: number | null;
  profit: number | null;
  details: Record<string, unknown>;
}

export interface Signal {
  symbol: string;
  direction: string;
  score: number;
  entry: number;
  stop_loss: number;
  take_profit: number;
  risk_reward: number;
  session: string;
  confirmations: string[];
  risk_status: string;
  risk_reasons: string[];
  lot_size: number | null;
  approval_key: string | null;
  icc_phase: string;
  amd_phase: string;
  entry_model: string;
}

export interface PendingApproval {
  event_key: string;
  event_type: string;
  event_time: number;
  symbol: string;
  direction: string;
  status: string;
  score: number | null;
  volume: number | null;
  entry: number | null;
  stop_loss: number | null;
  take_profit: number | null;
  risk_amount: number | null;
  details: Record<string, unknown>;
}

export interface TimeframeSummary {
  timeframe: string;
  direction: string;
  latest_close: number | null;
  atr: number;
  volatility: string;
  structure_events: number;
  sweeps: number;
  open_fvgs: number;
  health: string;
  candle_count: number;
  missing_candles: number;
}

export interface DashboardData {
  generated_at: number;
  account: {
    balance: number;
    equity: number;
    floating_pnl: number;
    currency: string;
    mode: string;
    server: string;
    login_masked: string;
  };
  market: {
    symbol: string;
    price: number;
    bid: number;
    ask: number;
    spread_points: number;
    spread_price: number;
    direction: string;
    session: string;
    as_of: number;
  };
  chart: { timeframe: string; candles: Candle[] };
  intelligence: { higher_timeframe_levels: number; timeframes: TimeframeSummary[] };
  signals: Signal[];
  strategy_rejections: Array<{
    direction: string;
    score: number;
    reasons: string[];
    created_at: number;
  }>;
  pending_approvals: PendingApproval[];
  reconciliation: {
    pending_dispatches: number;
    pending_keys: string[];
    protection_alerts: Record<string, unknown>[];
  };
  news: {
    allow_new_entries: boolean;
    reasons: string[];
    blocking_events: Array<{
      event_id: string;
      time: number;
      currency: string;
      impact: string;
      title: string;
      source: string;
    }>;
    calendar_available: boolean;
    calendar_reliable: boolean;
    fetched_at: number;
  };
  positions: Position[];
  history: JournalEvent[];
  journal: JournalEvent[];
  performance: {
    closed_trades: number;
    wins: number;
    losses: number;
    breakeven: number;
    realized_pnl: number;
    win_rate: number;
    profit_factor: number | null;
    maximum_drawdown: number;
    history_source: string;
  };
  risk: {
    daily_realized_pnl: number;
    weekly_realized_pnl: number;
    daily_limit: number;
    weekly_limit: number;
    daily_usage: number;
    weekly_usage: number;
    risk_per_trade: number;
    max_positions: number;
    open_positions: number;
    max_trades_per_day: number;
    trades_today: number;
    consecutive_losses: number;
  };
  ai: {
    provider: string;
    configured_provider: string;
    available: boolean;
    message: string;
    advisory: {
      symbol: string;
      generated_at: number;
      health_ok: boolean;
      deployment_ready: boolean;
      disclaimer: string;
      notes: {
        category: string;
        severity: string;
        message: string;
        evidence: Record<string, unknown>;
      }[];
    };
  };
  forward: {
    symbol: string;
    recorded_decisions: number;
    skipped_decisions: number;
    pending: number;
    cancelled: number;
    closed: number;
    net_profit: number;
    expectancy: number;
    win_rate: number;
    profit_factor: number | null;
    maximum_drawdown: number;
    max_consecutive_losses: number;
    total_commission: number;
    total_slippage: number;
    total_spread: number;
    total_swap: number;
    span_days: number;
    evidence_sufficient: boolean;
    deployment_ready: boolean;
    notes: string[];
  };
  connection: {
    connected: boolean;
    server: string;
    mode: string;
    login_masked: string;
    orders_permitted: boolean;
    operating_mode: string;
    requested_mode: string;
    mode_blockers: string[];
  };
  logs: string[];
  settings: {
    symbol: string;
    trading_mode: string;
    requested_mode: string;
    risk_per_trade: number;
    max_daily_loss: number;
    max_weekly_loss: number;
    max_spread_points: number;
    allowed_sessions: string[];
    ai_provider: string;
  };
  emergency_stop: { active: boolean; reason: string; updated_at: number };
}
