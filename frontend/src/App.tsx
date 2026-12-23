import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import type { ReactNode, Ref } from "react";
import type { DashboardData, JournalEvent, Position, Signal } from "./types";

const navigation = [
  ["overview", "Overview"],
  ["chart", "Live XAUUSD"],
  ["intelligence", "Market intelligence"],
  ["timeframes", "Multi-timeframe"],
  ["icc-amd", "ICC & AMD"],
  ["signals", "Trading signals"],
  ["positions", "Open positions"],
  ["history", "Order history"],
  ["journal", "Trade journal"],
  ["performance", "Performance"],
  ["risk", "Risk management"],
  ["ai-analysis", "AI analysis"],
  ["connection", "MT5 connection"],
  ["logs", "System logs"],
  ["settings", "Settings"],
  ["shutdown", "Emergency shutdown"],
] as const;

const currencyFormatters = new Map<string, Intl.NumberFormat>();
const numberFormatters = new Map<number, Intl.NumberFormat>();
const priceFormatter = new Intl.NumberFormat("en-US", {
  minimumFractionDigits: 2,
  maximumFractionDigits: 2,
});
const timestampFormatter = new Intl.DateTimeFormat("en-US", {
  dateStyle: "medium",
  timeStyle: "medium",
  timeZone: "UTC",
});

const currency = (value: number | null | undefined, code = "USD") => {
  if (value == null) return "Unavailable";
  let formatter = currencyFormatters.get(code);
  if (!formatter) {
    formatter = new Intl.NumberFormat("en-US", {
      style: "currency",
      currency: code,
      maximumFractionDigits: 2,
    });
    currencyFormatters.set(code, formatter);
  }
  return formatter.format(value);
};

const price = (value: number | null | undefined) =>
  value == null ? "Unavailable" : priceFormatter.format(value);

const number = (value: number | null | undefined, digits = 2) => {
  if (value == null) return "Unavailable";
  let formatter = numberFormatters.get(digits);
  if (!formatter) {
    formatter = new Intl.NumberFormat("en-US", { maximumFractionDigits: digits });
    numberFormatters.set(digits, formatter);
  }
  return formatter.format(value);
};

const timestamp = (value: number | null | undefined) =>
  value == null
    ? "Unavailable"
    : `${timestampFormatter.format(new Date(value * 1000))} UTC`;

function App() {
  const [data, setData] = useState<DashboardData | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [paused, setPaused] = useState(false);
  const [menuOpen, setMenuOpen] = useState(false);
  const [historyBusy, setHistoryBusy] = useState(false);
  const [historyMessage, setHistoryMessage] = useState("");
  const [shutdownBusy, setShutdownBusy] = useState(false);
  const [actionError, setActionError] = useState("");
  const [busy, setBusy] = useState<string | null>(null);
  const [authStatus, setAuthStatus] = useState<{ configured: boolean; authenticated: boolean } | null>(null);
  const [loginUsername, setLoginUsername] = useState("");
  const [loginPassword, setLoginPassword] = useState("");
  const [loginError, setLoginError] = useState("");
  const shutdownDialog = useRef<HTMLDialogElement>(null);
  const shutdownTrigger = useRef<HTMLButtonElement>(null);
  const shutdownHeading = useRef<HTMLHeadingElement>(null);
  const refreshInFlight = useRef<Promise<void> | null>(null);

  const refresh = useCallback(() => {
    if (refreshInFlight.current) return refreshInFlight.current;
    const request = (async () => {
      try {
        const response = await fetch("/api/dashboard", { cache: "no-store", credentials: "same-origin" });
        if (!response.ok) {
          const body = (await response.json().catch(() => null)) as
            | { detail?: string }
            | null;
          throw new Error(body?.detail || `Dashboard request failed (${response.status})`);
        }
        const snapshot = (await response.json()) as DashboardData;
        setData(snapshot);
        setError("");
      } catch (reason) {
        setError(
          reason instanceof Error
            ? reason.message
            : "Unable to load verified dashboard data. Check the API and try again.",
        );
      } finally {
        setLoading(false);
      }
    })();
    refreshInFlight.current = request;
    void request.finally(() => {
      if (refreshInFlight.current === request) refreshInFlight.current = null;
    });
    return request;
  }, []);

  useEffect(() => {
    void fetch("/api/auth/status", { credentials: "same-origin" })
      .then((response) => (response.ok ? response.json() : null))
      .then((status) => setAuthStatus(status as { configured: boolean; authenticated: boolean } | null))
      .catch(() => setAuthStatus(null));
  }, []);

  useEffect(() => {
    if (paused) return;
    let timer: number | undefined;
    let stopped = false;
    const schedule = () => {
      if (timer !== undefined) window.clearTimeout(timer);
      if (!stopped && !document.hidden) {
        timer = window.setTimeout(() => void poll(), 15_000);
      }
    };
    const poll = async () => {
      if (stopped || document.hidden) return;
      await refresh();
      schedule();
    };
    const onVisibilityChange = () => {
      if (document.hidden) {
        if (timer !== undefined) window.clearTimeout(timer);
      } else {
        void poll();
      }
    };
    void poll();
    document.addEventListener("visibilitychange", onVisibilityChange);
    return () => {
      stopped = true;
      if (timer !== undefined) window.clearTimeout(timer);
      document.removeEventListener("visibilitychange", onVisibilityChange);
    };
  }, [paused, refresh]);

  useEffect(() => {
    document.title = "GoldenEye | Trading Dashboard";
  }, []);

  const onSyncHistory = async () => {
    setHistoryBusy(true);
    setHistoryMessage("");
    setActionError("");
    try {
      const response = await fetch("/api/history/sync", { method: "POST" });
      const result = (await response.json()) as {
        imported?: number;
        detail?: string;
      };
      if (!response.ok) throw new Error(result.detail || "Unable to sync MT5 history.");
      setHistoryMessage(
        `${result.imported ?? 0} new closed trade${result.imported === 1 ? "" : "s"} imported.`,
      );
      await refresh();
    } catch (reason) {
      setActionError(
        reason instanceof Error ? reason.message : "Unable to sync MT5 history.",
      );
    } finally {
      setHistoryBusy(false);
    }
  };

  const confirmShutdown = async () => {
    setShutdownBusy(true);
    setActionError("");
    try {
      const response = await fetch("/api/emergency-stop", { method: "POST" });
      const result = (await response.json()) as { detail?: string };
      if (!response.ok) {
        throw new Error(
          result.detail || "Unable to persist the emergency shutdown. Use the CLI.",
        );
      }
      shutdownDialog.current?.close();
      await refresh();
      shutdownHeading.current?.focus();
    } catch (reason) {
      setActionError(
        reason instanceof Error ? reason.message : "Unable to activate shutdown.",
      );
    } finally {
      setShutdownBusy(false);
    }
  };

  const act = async (label: string, path: string) => {
    setBusy(label);
    setActionError("");
    try {
      const response = await fetch(path, { method: "POST", credentials: "same-origin" });
      const result = (await response.json()) as { detail?: string };
      if (!response.ok) throw new Error(result.detail || `${label} failed.`);
      await refresh();
    } catch (reason) {
      setActionError(reason instanceof Error ? reason.message : `${label} failed.`);
    } finally {
      setBusy(null);
    }
  };

  const lastUpdated = useMemo(
    () => (data ? timestamp(data.generated_at) : "Not yet received"),
    [data],
  );

  const navigateTo = () => setMenuOpen(false);

  const submitLogin = async (event: React.FormEvent) => {
    event.preventDefault();
    setLoginError("");
    try {
      const response = await fetch("/api/auth/login", {
        method: "POST",
        credentials: "same-origin",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ username: loginUsername, password: loginPassword }),
      });
      if (!response.ok) {
        const body = (await response.json().catch(() => null)) as { detail?: string } | null;
        throw new Error(body?.detail || "Sign-in failed.");
      }
      setLoginPassword("");
      setAuthStatus({ configured: true, authenticated: true });
      await refresh();
    } catch (reason) {
      setLoginError(reason instanceof Error ? reason.message : "Sign-in failed.");
    }
  };

  if (authStatus?.configured && !authStatus.authenticated) {
    return (
      <main className="app-shell" style={{ display: "grid", placeItems: "center", minHeight: "100vh" }}>
        <form className="panel" onSubmit={submitLogin} style={{ maxWidth: 380, width: "100%" }}>
          <p className="panel-kicker">LOCAL OPERATOR ACCESS</p>
          <h1 className="panel-title" style={{ fontSize: "1.25rem", marginBottom: 12 }}>Sign in to GOLDEN EYE</h1>
          <label className="muted-label" htmlFor="login-username">Username</label>
          <input id="login-username" style={{ display: "block", width: "100%", marginTop: 4, padding: "8px 10px", borderRadius: 6, border: "1px solid var(--border)", background: "var(--surface-raised)", color: "var(--text)" }} autoComplete="username" value={loginUsername} onChange={(event) => setLoginUsername(event.target.value)} required />
          <label className="muted-label" htmlFor="login-password" style={{ display: "block", marginTop: 10 }}>Password</label>
          <input id="login-password" style={{ display: "block", width: "100%", marginTop: 4, padding: "8px 10px", borderRadius: 6, border: "1px solid var(--border)", background: "var(--surface-raised)", color: "var(--text)" }} type="password" autoComplete="current-password" value={loginPassword} onChange={(event) => setLoginPassword(event.target.value)} required />
          {loginError && <p className="panel-note" style={{ color: "#f59e0b" }}>{loginError}</p>}
          <button className="button button-gold" type="submit" style={{ marginTop: 14 }}>Sign in</button>
        </form>
      </main>
    );
  }
  const closeShutdownDialog = () => {
    shutdownDialog.current?.close();
    shutdownTrigger.current?.focus();
  };

  return (
    <div className="app-shell">
      <a className="skip-link" href="#main-content">
        Skip to content
      </a>
      <aside className="sidebar" aria-label="Primary navigation">
        <a className="brand" href="#overview" onClick={navigateTo}>
          <span className="brand-mark" aria-hidden="true">
            G
          </span>
          <span>
            <strong>GOLDEN EYE</strong>
            <small>TRADING SYSTEM</small>
          </span>
        </a>
        <p className="nav-label">WORKSPACE</p>
        <nav className="side-nav">
          {navigation.map(([id, label]) => (
            <a
              className={id === "shutdown" ? "nav-link nav-danger" : "nav-link"}
              href={`#${id}`}
              key={id}
              onClick={navigateTo}
            >
              <span className="nav-indicator" aria-hidden="true" />
              {label}
            </a>
          ))}
        </nav>
        <div className="sidebar-footer">
          <span className="live-dot" aria-hidden="true" />
          <span>Read-only dashboard</span>
        </div>
      </aside>

      <div className="main-column">
        <header className="topbar">
          <div className="topbar-leading">
            <button
              className="menu-toggle"
              type="button"
              aria-expanded={menuOpen}
              aria-controls="mobile-navigation"
              onClick={() => setMenuOpen((open) => !open)}
            >
              {menuOpen ? "Close menu" : "Menu"}
            </button>
            <div className="mobile-brand">
              <span className="brand-mark" aria-hidden="true">G</span>
              <strong>GOLDEN EYE</strong>
            </div>
            <div className="crumb">Terminal <span>/</span> Overview</div>
          </div>
          <div className="topbar-actions">
            {data?.market && (
              <div className="topbar-instrument" aria-label="Live gold market quote">
                <span>{data.market.symbol}</span>
                <strong>{price(data.market.price)}</strong>
                <small>{number(data.market.spread_points, 0)} pts</small>
              </div>
            )}
            <span className={`status-chip${data?.connection.connected === undefined ? "" : data.connection.connected ? " good" : " bad"}`}>
              <span className="status-dot" aria-hidden="true" />
              {data?.connection.connected === undefined
                ? "MT5 status unavailable"
                : data.connection.connected
                  ? "MT5 connected"
                  : "MT5 unavailable"}
            </span>
            <span className="mode-chip">
              {data?.connection.operating_mode ?? "Mode unavailable"}
            </span>
            <button className="button button-quiet" onClick={() => void refresh()} type="button">
              Refresh data
            </button>
            {authStatus?.configured && authStatus.authenticated && (
              <button className="button button-quiet" type="button" onClick={() => void fetch("/api/auth/logout", { method: "POST", credentials: "same-origin" }).then(() => setAuthStatus({ configured: true, authenticated: false }))}>
                Sign out
              </button>
            )}
          </div>
        </header>

        {menuOpen && (
          <nav className="mobile-nav" id="mobile-navigation" aria-label="Mobile navigation">
            {navigation.map(([id, label]) => (
              <a href={`#${id}`} key={id} onClick={navigateTo}>{label}</a>
            ))}
          </nav>
        )}

        <main id="main-content" className="dashboard-main">
          <div className="page-heading">
            <div>
              <p className="eyebrow">MARKET OPERATIONS</p>
              <h1>Overview</h1>
              <p className="page-subtitle">Verified {data?.market.symbol ?? "market"} account, market and system data.</p>
            </div>
            <div className="refresh-controls">
              <p className={error ? "refresh-line alert-text" : "refresh-line"} role="status" aria-live="polite">
                {loading && !data
                  ? "Connecting to local dashboard API…"
                  : error
                    ? `Data refresh failed. Showing last verified snapshot from ${lastUpdated}.`
                    : `Updated ${lastUpdated}`}
              </p>
              <button
                type="button"
                className="text-button"
                onClick={() => setPaused((value) => !value)}
              >
                {paused ? "Resume updates" : "Pause updates"}
              </button>
            </div>
          </div>

          {error && (
            <div className="alert-banner" role="alert">
              <strong>Live data unavailable.</strong>
              <span>{error}</span>
              <button className="button button-quiet" type="button" onClick={() => void refresh()}>
                Retry connection
              </button>
            </div>
          )}

          {!data && loading ? (
            <section className="loading-panel" aria-label="Loading dashboard data">
              <span className="loading-ring" aria-hidden="true" />
              <h2>Connecting to verified data sources</h2>
              <p>Waiting for the local API, MetaTrader 5 and the trading database.</p>
            </section>
          ) : !data ? (
            <section className="loading-panel error-panel">
              <span className="status-symbol" aria-hidden="true">!</span>
              <h2>Dashboard data could not be loaded</h2>
              <p>Start the local API and confirm the MetaTrader 5 terminal is available.</p>
              <button className="button button-gold" type="button" onClick={() => void refresh()}>
                Retry connection
              </button>
            </section>
          ) : (
            <>
              <section className="metric-grid" id="overview" aria-label="Account overview">
                <MetricCard label="Account balance" value={currency(data.account.balance, data.account.currency)} detail={data.account.currency} />
                <MetricCard label="Account equity" value={currency(data.account.equity, data.account.currency)} detail="Verified MT5 account snapshot" />
                <MetricCard
                  label="Floating P&L"
                  value={currency(data.account.floating_pnl, data.account.currency)}
                  detail="Open account positions"
                  tone={tone(data.account.floating_pnl)}
                />
                <MetricCard
                  label="Realised P&L"
                  value={currency(data.performance.realized_pnl, data.account.currency)}
                  detail={`${data.performance.closed_trades} closed trades in journal`}
                  tone={tone(data.performance.realized_pnl)}
                />
                <MetricCard label={`${data.market.symbol} price`} value={price(data.market.price)} detail={`Bid ${price(data.market.bid)} · Ask ${price(data.market.ask)}`} />
                <MetricCard label="Current spread" value={`${number(data.market.spread_points, 0)} pts`} detail={`${price(data.market.spread_price)} price units`} />
              </section>

              <section className="market-command-strip" aria-label="Verified market status">
                <div>
                  <span className="muted-label">Market bias</span>
                  <strong>{formatDirection(data.market.direction)}</strong>
                </div>
                <div>
                  <span className="muted-label">Trading session</span>
                  <strong>{formatDirection(data.market.session)}</strong>
                </div>
                <div>
                  <span className="muted-label">Daily risk usage</span>
                  <strong>{number(data.risk.daily_usage * 100, 1)}%</strong>
                </div>
                <div>
                  <span className="muted-label">Weekly risk usage</span>
                  <strong>{number(data.risk.weekly_usage * 100, 1)}%</strong>
                </div>
                <div>
                  <span className="muted-label">Recent setups</span>
                  <strong>{data.signals.length}</strong>
                </div>
                <div>
                  <span className={`status-dot ${data.connection.connected ? "good" : "bad"}`} aria-hidden="true" />
                  <span className="muted-label">MT5</span>
                  <strong>{data.connection.connected ? "Connected" : "Unavailable"}</strong>
                </div>
              </section>

              <section className="content-grid lead-grid">
                <Panel id="chart" title={`Live ${data.market.symbol} chart`} eyebrow={`MARKET · ${data.chart.timeframe}`}>
                  <CandleChart candles={data.chart.candles} symbol={data.market.symbol} />
                  <div className="chart-foot">
                    <span>Current price <strong>{price(data.market.price)}</strong></span>
                    <span>{data.market.session.replaceAll("_", " ")} session</span>
                    <span>As of {timestamp(data.market.as_of)}</span>
                  </div>
                </Panel>
                <Panel id="intelligence" title="Market intelligence" eyebrow="RULE-BASED ANALYSIS">
                  <div className="direction-block">
                    <div className="direction-orb" aria-hidden="true">{directionInitial(data.market.direction)}</div>
                    <div>
                      <span className="muted-label">H1 market direction</span>
                      <strong>{formatDirection(data.market.direction)}</strong>
                    </div>
                    <StatusPill value={data.market.direction} />
                  </div>
                  <div className="intel-stats">
                    <DataPair label="Trading session" value={data.market.session.replaceAll("_", " ")} />
                    <DataPair label="Higher-timeframe levels" value={number(data.intelligence.higher_timeframe_levels, 0)} />
                    <DataPair label="Open positions" value={number(data.positions.length, 0)} />
                    <DataPair label="Analysis timestamp" value={timestamp(data.market.as_of)} />
                  </div>
                  <p className="panel-note">Direction and levels are derived from confirmed candles; this panel does not generate trade instructions.</p>
                </Panel>
              </section>

              <Panel id="timeframes" title="Multi-timeframe analysis" eyebrow="CONFIRMED CANDLES" className="section-panel">
                <div className="table-scroll" tabIndex={0} aria-label="Scrollable multi-timeframe table">
                  <table>
                    <thead><tr><th>Timeframe</th><th>Direction</th><th>Last close</th><th>ATR</th><th>Volatility</th><th>Structure</th><th>Sweeps</th><th>Open FVGs</th><th>Data health</th></tr></thead>
                    <tbody>
                      {data.intelligence.timeframes.map((item) => (
                        <tr key={item.timeframe}>
                          <td className="strong-cell">{item.timeframe}</td>
                          <td><StatusPill value={item.direction} /></td>
                          <td className="numeric">{price(item.latest_close)}</td>
                          <td className="numeric">{price(item.atr)}</td>
                          <td>{item.volatility}</td>
                          <td>{item.structure_events}</td>
                          <td>{item.sweeps}</td>
                          <td>{item.open_fvgs}</td>
                          <td><StatusPill value={item.health} /></td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
                <p className="table-hint">Scroll horizontally to view all columns.</p>
              </Panel>

              <Panel id="icc-amd" title="ICC & AMD analysis" eyebrow="ENTRY STATE MACHINE" className="section-panel">
                {data.signals.length ? (
                  <div className="icc-amd-grid">
                    {data.signals.map((signal, index) => (
                      <article className="icc-amd-card" key={`${signal.direction}-${index}`}>
                        <div className="icc-amd-heading">
                          <div>
                            <span className="muted-label">{signal.direction} SETUP</span>
                            <strong>{signal.symbol}</strong>
                          </div>
                          <StatusPill value={signal.risk_status} />
                        </div>
                        <div className="icc-amd-phases">
                          <div>
                            <span className="muted-label">ICC phase</span>
                            <strong>{signal.icc_phase}</strong>
                          </div>
                          <span className="phase-arrow" aria-hidden="true">→</span>
                          <div>
                            <span className="muted-label">AMD phase</span>
                            <strong>{signal.amd_phase}</strong>
                          </div>
                        </div>
                        <DataPair label="Entry model" value={signal.entry_model} />
                        <DataPair label="Setup score" value={number(signal.score, 0)} />
                        <DataPair label="Risk / reward" value={`${number(signal.risk_reward)}R`} />
                      </article>
                    ))}
                  </div>
                ) : (
                  <EmptyState
                    title="No validated ICC / AMD setup"
                    description="The state machine has no current proposal that passed the verified strategy conditions."
                  />
                )}
                <p className="panel-note">ICC and AMD phases are displayed only for risk-reviewed strategy proposals. They are not independent trade instructions.</p>
              </Panel>

              <Panel id="signals" title="Trading signals" eyebrow="CURRENT STRATEGY OUTPUT" className="section-panel">
                {data.signals.length ? (
                  <div className="table-scroll" tabIndex={0} aria-label="Scrollable current signals">
                    <table>
                      <thead><tr><th>Symbol</th><th>Direction</th><th>Score</th><th>Entry</th><th>Stop</th><th>Target</th><th>R:R</th><th>ICC / AMD</th><th>Risk check</th><th>Size</th></tr></thead>
                      <tbody>{data.signals.map((signal, index) => <SignalRow key={`${signal.direction}-${index}`} signal={signal} />)}</tbody>
                    </table>
                  </div>
                ) : <EmptyState title="No current signals" description="No setup currently meets the strategy rules. New data is checked on the next refresh." />}
                <div className="divider" />
                <p className="panel-kicker">HUMAN APPROVAL QUEUE</p>
                <h3 className="panel-title" style={{fontSize:"1rem", marginBottom:10}}>
                  {data.connection.operating_mode === "HUMAN_APPROVED_DEMO"
                    ? "Pending approvals (approval submits a demo order after revalidation)"
                    : "Pending approvals (decision recorded only; no orders sent)"}
                </h3>
                {data.pending_approvals.length ? (
                  <div className="table-scroll" tabIndex={0} aria-label="Pending trade approvals">
                    <table>
                      <thead><tr><th>Time</th><th>Direction</th><th>Score</th><th>Entry</th><th>Stop</th><th>Target</th><th>Lots</th><th>Action</th></tr></thead>
                      <tbody>{data.pending_approvals.map((item) => (
                        <tr key={item.event_key}>
                          <td>{timestamp(item.event_time)}</td>
                          <td><span className={`side ${item.direction === "BULLISH" ? "bullish" : "bearish"}`}>{item.direction}</span></td>
                          <td>{item.score ?? "-"}</td>
                          <td>{price(item.entry)}</td>
                          <td>{price(item.stop_loss)}</td>
                          <td>{price(item.take_profit)}</td>
                          <td>{number(item.volume, 2)}</td>
                          <td>
                            <div style={{display:"flex", gap:8}}>
                              <button className="btn" onClick={() => act("Approve trade", `/api/approvals/${encodeURIComponent(item.event_key)}/approve`)} disabled={busy !== null}>Approve</button>
                              <button className="btn ghost" onClick={() => act("Reject trade", `/api/approvals/${encodeURIComponent(item.event_key)}/reject`)} disabled={busy !== null}>Reject</button>
                            </div>
                          </td>
                        </tr>
                      ))}</tbody>
                    </table>
                  </div>
                ) : <EmptyState title="No pending approvals" description="Risk-approved proposals will appear here and wait for your explicit decision. Approval does not place an order in this slice." />}
                {data.strategy_rejections.length > 0 && (
                  <details className="details-block">
                    <summary>View {data.strategy_rejections.length} strategy rejection{data.strategy_rejections.length === 1 ? "" : "s"}</summary>
                    <ul className="rejection-list">
                      {data.strategy_rejections.map((item, index) => <li key={`${item.direction}-${index}`}><strong>{item.direction}</strong><span>Score {item.score}</span><span>{item.reasons.join(", ")}</span></li>)}
                    </ul>
                  </details>
                )}
              </Panel>

              <Panel id="positions" title="Open positions" eyebrow="LIVE MT5 POSITIONS" className="section-panel">
                {data.positions.length ? <PositionTable positions={data.positions} code={data.account.currency} /> : <EmptyState title="No open positions" description="Open positions will appear here when the connected MT5 account reports them." />}
              </Panel>

              <section className="content-grid">
                <Panel id="history" title="Order history" eyebrow="CLOSED MT5 DEALS">
                  <div className="panel-actions">
                    <p className="panel-note">{data.performance.history_source}</p>
                    <button className="button button-quiet" type="button" onClick={() => void onSyncHistory()} disabled={historyBusy}>
                      {historyBusy ? "Syncing history…" : "Sync MT5 history"}
                    </button>
                  </div>
                  {historyMessage && <p className="inline-success" role="status">{historyMessage}</p>}
                  {data.history.length ? <HistoryTable events={data.history} code={data.account.currency} /> : <EmptyState title="No closed trades in the journal" description="Import closed MT5 trade history to populate realised performance." />}
                </Panel>
                <Panel id="journal" title="Trade journal" eyebrow="RECENT DECISIONS">
                  {data.journal.length ? <JournalList events={data.journal} code={data.account.currency} /> : <EmptyState title="Journal is empty" description="Strategy, risk and execution events will appear here after a validation run." />}
                </Panel>
              </section>

              <Panel id="performance" title="Performance analytics" eyebrow="CLOSED-TRADE JOURNAL" className="section-panel">
                <div className="analytics-grid">
                  <MetricCard label="Closed trades" value={number(data.performance.closed_trades, 0)} detail={`${data.performance.wins} wins · ${data.performance.losses} losses`} />
                  <MetricCard label="Win rate" value={data.performance.closed_trades ? `${number(data.performance.win_rate * 100, 1)}%` : "Unavailable"} detail={`${data.performance.breakeven} breakeven`} />
                  <MetricCard label="Profit factor" value={data.performance.profit_factor == null ? "Unavailable" : number(data.performance.profit_factor)} detail="Gross profit ÷ gross loss" />
                  <MetricCard label="Maximum drawdown" value={data.performance.closed_trades ? currency(data.performance.maximum_drawdown, data.account.currency) : "Unavailable"} detail="Journaled closed trades" tone={data.performance.maximum_drawdown > 0 ? "negative" : ""} />
                </div>
                {data.performance.closed_trades === 0 && <p className="panel-note">Performance metrics remain unavailable until closed trades are imported. No values are estimated.</p>}
              </Panel>

              <Panel id="risk" title="Risk management" eyebrow="LIMITS AND USAGE" className="section-panel">
                <div className="risk-grid">
                  <RiskMeter label="Daily loss usage" usage={data.risk.daily_usage} amount={data.risk.daily_realized_pnl} limit={data.risk.daily_limit} code={data.account.currency} />
                  <RiskMeter label="Weekly loss usage" usage={data.risk.weekly_usage} amount={data.risk.weekly_realized_pnl} limit={data.risk.weekly_limit} code={data.account.currency} />
                </div>
                <div className="data-grid risk-facts">
                  <DataPair label="Risk per trade" value={`${number(data.risk.risk_per_trade * 100, 2)}% of equity`} />
                  <DataPair label="Open positions" value={`${data.risk.open_positions} / ${data.risk.max_positions}`} />
                  <DataPair label="Trades today" value={`${data.risk.trades_today} / ${data.risk.max_trades_per_day}`} />
                  <DataPair label="Consecutive losses" value={number(data.risk.consecutive_losses, 0)} />
                </div>
                <p className="panel-note">Realised risk usage is based on closed trades in the local journal. Sync MT5 history to refresh it.</p>
                <div className="data-grid risk-facts" style={{marginTop:12}}>
                  <DataPair label="News gate" value={data.news.allow_new_entries ? "Entries allowed" : "New entries blocked"} />
                  <DataPair label="Calendar" value={data.news.calendar_available ? (data.news.calendar_reliable ? "Connected" : "Unreliable / stale") : "Unavailable"} />
                </div>
                {data.news.reasons.length > 0 && <p className="panel-note" style={{color:"#f59e0b"}}>News fail-safe: {data.news.reasons.join(", ")}.</p>}
                <div className="data-grid risk-facts" style={{marginTop:12}}>
                  <DataPair label="Pending order dispatches" value={number(data.reconciliation.pending_dispatches, 0)} />
                  <DataPair label="Protection alerts" value={number(data.reconciliation.protection_alerts.length, 0)} />
                </div>
                <button type="button" className="button button-quiet" disabled={busy !== null} onClick={() => void act("Reconcile executions", "/api/executions/reconcile")}>
                  {busy === "Reconcile executions" ? "Reconciling..." : "Reconcile executions"}
                </button>
              </Panel>

              <section className="content-grid">
                <Panel id="ai-analysis" title="AI analysis" eyebrow="DETERMINISTIC ADVISORY">
                  <div className="empty-status">
                    <span className="status-symbol" aria-hidden="true">AI</span>
                    <div><strong>{data.ai.available ? `Read-only advisory active (${data.ai.provider})` : "External AI unavailable; deterministic advisory active"}</strong><p>{data.ai.message}</p><small>{data.ai.advisory.disclaimer}</small></div>
                  </div>
                  <ul className="advisory-list">
                    {data.ai.advisory.notes.map((note, index) => (
                      <li className="advisory-item" key={`${note.category}-${index}`}>
                        <StatusPill value={note.severity} />
                        <div>
                          <strong>{note.category}</strong>
                          <span>{note.message}</span>
                          <small>{JSON.stringify(note.evidence)}</small>
                        </div>
                      </li>
                    ))}
                  </ul>
                </Panel>
                <Panel id="connection" title="MT5 connection" eyebrow="VERIFIED ACCOUNT">
                  <div className="connection-state">
                    <StatusPill value={data.connection.connected ? "connected" : "disconnected"} />
                    <strong>{data.connection.server}</strong>
                  </div>
                  <div className="data-grid">
                    <DataPair label="Account" value={data.connection.login_masked} />
                    <DataPair label="Account type" value={data.connection.mode} />
                    <DataPair label="Operating mode" value={data.connection.operating_mode} />
                    <DataPair label="Orders permitted" value={data.connection.orders_permitted ? "Yes" : "No"} />
                  </div>
                  {data.connection.mode_blockers.length > 0 && <p className="panel-note">Mode blockers: {data.connection.mode_blockers.join(", ")}</p>}
                </Panel>
              </section>

              <Panel id="forward-evidence" title="Forward paper evidence" eyebrow="OUT-OF-TIME DEMO LEDGER" className="section-panel">
                <div className="data-grid risk-facts">
                  <DataPair label="Closed paper trades" value={`${data.forward.closed} / pending ${data.forward.pending} / cancelled ${data.forward.cancelled}`} />
                  <DataPair label="Net paper P&L" value={currency(data.forward.net_profit, data.account.currency)} />
                  <DataPair label="Expectancy after costs" value={currency(data.forward.expectancy, data.account.currency)} />
                  <DataPair label="Win rate" value={`${number(data.forward.win_rate * 100, 1)}%`} />
                  <DataPair label="Max drawdown" value={currency(data.forward.maximum_drawdown, data.account.currency)} />
                  <DataPair label="Span / evidence gate" value={`${data.forward.span_days} days · ${data.forward.evidence_sufficient ? "sample reached" : "insufficient"}`} />
                </div>
                <p className="panel-note">
                  Recorded from closed-candle proposals at H1 close and resolved only with subsequent M5 bars, with spread, slippage, commission and swap. Execution is disabled: {data.forward.deployment_ready ? "deployment ready" : "never authorizes orders"}.
                </p>
                {data.forward.notes.map((note) => <p className="panel-note" key={note}>{note}</p>)}
              </Panel>

              <Panel id="logs" title="System logs" eyebrow="LATEST LOCAL LOG ENTRIES" className="section-panel">
                {data.logs.length ? <pre className="log-view" tabIndex={0} aria-label="Scrollable recent system logs">{data.logs.map((line, index) => <span className="log-line" key={`${index}-${line}`}>{line}</span>)}</pre> : <EmptyState title="No log entries available" description="The configured application log has no readable entries yet." />}
              </Panel>

              <Panel id="settings" title="Settings" eyebrow="READ-ONLY CONFIGURATION" className="section-panel">
                <div className="data-grid settings-grid">
                  <DataPair label="Trading symbol" value={data.settings.symbol} />
                  <DataPair label="Requested mode" value={data.settings.requested_mode} />
                  <DataPair label="Effective mode" value={data.settings.trading_mode} />
                  <DataPair label="Risk per trade" value={`${number(data.settings.risk_per_trade * 100, 2)}%`} />
                  <DataPair label="Daily loss limit" value={`${number(data.settings.max_daily_loss * 100, 2)}%`} />
                  <DataPair label="Weekly loss limit" value={`${number(data.settings.max_weekly_loss * 100, 2)}%`} />
                  <DataPair label="Maximum spread" value={`${number(data.settings.max_spread_points, 0)} points`} />
                  <DataPair label="Allowed sessions" value={data.settings.allowed_sessions.join(", ")} />
                  <DataPair label="AI provider" value={data.settings.ai_provider} />
                </div>
                <p className="panel-note">Configuration is read-only in this dashboard. Edit local environment settings and restart the API to apply changes.</p>
              </Panel>

              <Panel id="shutdown" title="Emergency shutdown" eyebrow="SAFETY CONTROL" className={data.emergency_stop.active ? "section-panel shutdown-panel is-active" : "section-panel shutdown-panel"} headingRef={shutdownHeading}>
                <div className="shutdown-content">
                  <div>
                    <div className="shutdown-state">
                      <StatusPill value={data.emergency_stop.active ? "active" : "clear"} />
                      <strong>{data.emergency_stop.active ? "Emergency stop is active" : "Emergency stop is clear"}</strong>
                    </div>
                    <p className="panel-note">
                      Activating the stop latches a persistent veto on risk approval and execution. Clearing requires a healthy monitoring run from the CLI.
                    </p>
                    {data.emergency_stop.reason && <p className="stop-reason">Reason: {data.emergency_stop.reason}</p>}
                  </div>
                  <button
                    ref={shutdownTrigger}
                    className="button button-danger"
                    type="button"
                    disabled={data.emergency_stop.active || shutdownBusy}
                    onClick={() => shutdownDialog.current?.showModal()}
                  >
                    {data.emergency_stop.active ? "Shutdown active" : "Activate emergency shutdown"}
                  </button>
                </div>
              </Panel>

              {actionError && <div className="alert-banner" role="alert"><strong>Action failed.</strong><span>{actionError}</span></div>}
              <footer className="footer-note">
                <span>GoldenEye AI · Read-only market dashboard</span>
                <span>Account and market data are sourced from verified MT5 snapshots.</span>
              </footer>
            </>
          )}
        </main>
      </div>

      <dialog
        className="confirm-dialog"
        ref={shutdownDialog}
        aria-labelledby="shutdown-dialog-title"
        onCancel={(event) => {
          event.preventDefault();
          closeShutdownDialog();
        }}
        onKeyDown={(event) => {
          if (event.key === "Escape") {
            event.preventDefault();
            closeShutdownDialog();
          }
        }}
      >
        <div className="dialog-content">
          <p className="eyebrow">SAFETY CONTROL</p>
          <h2 id="shutdown-dialog-title">Activate emergency shutdown?</h2>
          <p>This will persistently block risk approvals and order execution. The stop can be cleared only after all monitoring checks are healthy.</p>
          <div className="dialog-actions">
            <button className="button button-quiet" type="button" onClick={closeShutdownDialog}>Cancel</button>
            <button className="button button-danger" type="button" onClick={() => void confirmShutdown()} disabled={shutdownBusy}>
              {shutdownBusy ? "Activating…" : "Activate shutdown"}
            </button>
          </div>
        </div>
      </dialog>
    </div>
  );
}

function MetricCard({ label, value, detail, tone = "" }: { label: string; value: string; detail: string; tone?: string }) {
  return <article className="metric-card"><p>{label}</p><strong className={`metric-value ${tone}`}>{value}</strong><small>{detail}</small></article>;
}

function Panel({ id, title, eyebrow, children, className = "", headingRef }: { id: string; title: string; eyebrow: string; children: ReactNode; className?: string; headingRef?: Ref<HTMLHeadingElement> }) {
  return <section className={`panel ${className}`} id={id} aria-labelledby={`${id}-title`}><div className="panel-heading"><div><p className="eyebrow">{eyebrow}</p><h2 id={`${id}-title`} ref={headingRef} tabIndex={headingRef ? -1 : undefined}>{title}</h2></div></div>{children}</section>;
}

function DataPair({ label, value }: { label: string; value: string }) {
  return <div className="data-pair"><span>{label}</span><strong>{value}</strong></div>;
}

function StatusPill({ value }: { value: string }) {
  const normalized = value.toLowerCase();
  const kind = ["bullish", "connected", "reliable", "approved", "clear", "normal", "protected"].includes(normalized)
    ? "positive"
    : ["bearish", "unreliable", "unprotected", "rejected", "active", "high"].includes(normalized)
      ? "negative"
      : "neutral";
  return <span className={`status-pill ${kind}`}><span className="pill-dot" aria-hidden="true" />{formatDirection(value)}</span>;
}

function EmptyState({ title, description }: { title: string; description: string }) {
  return <div className="empty-state"><span className="empty-mark" aria-hidden="true">—</span><strong>{title}</strong><p>{description}</p></div>;
}

function SignalRow({ signal }: { signal: Signal }) {
  return <tr><td className="strong-cell">{signal.symbol}</td><td><StatusPill value={signal.direction} /></td><td>{signal.score}</td><td className="numeric">{price(signal.entry)}</td><td className="numeric">{price(signal.stop_loss)}</td><td className="numeric">{price(signal.take_profit)}</td><td>{number(signal.risk_reward)}R</td><td>{signal.icc_phase} / {signal.amd_phase}<small className="row-note">{signal.entry_model}</small></td><td><StatusPill value={signal.risk_status} />{signal.risk_reasons.length > 0 && <small className="row-note">{signal.risk_reasons.join(", ")}</small>}</td><td>{signal.lot_size == null ? "Unavailable" : number(signal.lot_size, 2)}</td></tr>;
}

function PositionTable({ positions, code }: { positions: Position[]; code: string }) {
  return <div className="table-scroll" tabIndex={0} aria-label="Scrollable open positions"><table><thead><tr><th>Ticket</th><th>Symbol</th><th>Direction</th><th>Volume</th><th>Entry</th><th>Stop</th><th>Target</th><th>Floating P&L</th><th>Protection</th></tr></thead><tbody>{positions.map((position) => <tr key={position.ticket}><td className="numeric">{position.ticket}</td><td>{position.symbol}</td><td><StatusPill value={position.direction} /></td><td>{number(position.volume, 2)}</td><td className="numeric">{price(position.entry)}</td><td className="numeric">{price(position.stop_loss)}</td><td className="numeric">{price(position.take_profit)}</td><td className={`numeric ${tone(position.floating_pnl)}`}>{currency(position.floating_pnl, code)}</td><td><StatusPill value={position.protected ? "protected" : "unprotected"} /></td></tr>)}</tbody></table><p className="table-hint">Scroll horizontally to view all columns.</p></div>;
}

function HistoryTable({ events, code }: { events: JournalEvent[]; code: string }) {
  return <div className="table-scroll" tabIndex={0} aria-label="Scrollable closed trade history"><table><thead><tr><th>Closed at</th><th>Position</th><th>Symbol</th><th>Volume</th><th>Exit price</th><th>Realised P&L</th></tr></thead><tbody>{events.map((event) => <tr key={event.event_key}><td>{timestamp(event.event_time)}</td><td>{event.ticket ?? "Unavailable"}</td><td>{event.symbol}</td><td>{event.volume == null ? "Unavailable" : number(event.volume, 2)}</td><td>{price(event.entry)}</td><td className={`numeric ${tone(event.profit)}`}>{currency(event.profit, code)}</td></tr>)}</tbody></table><p className="table-hint">Scroll horizontally to view all columns.</p></div>;
}

function JournalList({ events, code }: { events: JournalEvent[]; code: string }) {
  return <ol className="journal-list">{events.slice(0, 10).map((event) => <li key={event.event_key}><span className="journal-marker" aria-hidden="true" /><div className="journal-body"><div className="journal-title"><strong>{event.event_type.replaceAll("_", " ")}</strong><span>{event.status || "recorded"}</span></div><p>{event.symbol}{event.direction ? ` · ${event.direction}` : ""}{event.score != null ? ` · Score ${event.score}` : ""}{event.profit != null ? ` · ${currency(event.profit, code)}` : ""}</p><time dateTime={new Date(event.event_time * 1000).toISOString()}>{timestamp(event.event_time)}</time></div></li>)}</ol>;
}

function RiskMeter({ label, usage, amount, limit, code }: { label: string; usage: number; amount: number; limit: number; code: string }) {
  const percent = Math.min(100, Math.max(0, usage * 100));
  return <div className="risk-meter"><div className="risk-meter-head"><strong>{label}</strong><span>{number(usage * 100, 1)}% used</span></div><div className="meter-track" role="progressbar" aria-label={label} aria-valuemin={0} aria-valuemax={100} aria-valuenow={percent}><span style={{ width: `${percent}%` }} /></div><div className="risk-meter-foot"><span>Realised loss {currency(Math.max(0, -amount), code)}</span><span>Limit {currency(limit, code)}</span></div></div>;
}

function CandleChart({ candles, symbol }: { candles: DashboardData["chart"]["candles"]; symbol: string }) {
  if (!candles.length) return <EmptyState title="Chart data unavailable" description="No verified M5 candles were returned by MT5." />;
  const width = 960;
  const height = 300;
  const padding = { top: 16, right: 12, bottom: 20, left: 12 };
  const values = candles.flatMap((item) => [item.high, item.low]);
  const min = Math.min(...values);
  const max = Math.max(...values);
  const span = max - min || 1;
  const plotHeight = height - padding.top - padding.bottom;
  const step = (width - padding.left - padding.right) / candles.length;
  const y = (value: number) => padding.top + ((max - value) / span) * plotHeight;
  const candleWidth = Math.max(2, Math.min(7, step * 0.62));
  const firstTime = candles[0]?.time;
  const lastTime = candles.at(-1)?.time;
  return <figure className="chart-figure"><svg className="price-chart" viewBox={`0 0 ${width} ${height}`} role="img" aria-labelledby="chart-title chart-desc" preserveAspectRatio="none"><title id="chart-title">{symbol} five-minute candlestick chart</title><desc id="chart-desc">{candles.length} verified MetaTrader 5 candles, ranging from {price(min)} to {price(max)}.</desc><line className="chart-grid" x1={padding.left} x2={width - padding.right} y1={height * 0.25} y2={height * 0.25} /><line className="chart-grid" x1={padding.left} x2={width - padding.right} y1={height * 0.5} y2={height * 0.5} /><line className="chart-grid" x1={padding.left} x2={width - padding.right} y1={height * 0.75} y2={height * 0.75} />{candles.map((item, index) => { const x = padding.left + index * step + step / 2; const rising = item.close >= item.open; const top = y(Math.max(item.open, item.close)); const bodyHeight = Math.max(1.5, Math.abs(y(item.open) - y(item.close))); return <g key={item.time} className={rising ? "candle-up" : "candle-down"}><line x1={x} x2={x} y1={y(item.high)} y2={y(item.low)} /><rect x={x - candleWidth / 2} y={top} width={candleWidth} height={bodyHeight} rx="1" /></g>; })}</svg><figcaption className="chart-axis"><span>{timestamp(firstTime)}</span><span>High {price(max)} · Low {price(min)}</span><span>{timestamp(lastTime)}</span></figcaption></figure>;
}

function directionInitial(value: string) {
  return value === "BULLISH" ? "↑" : value === "BEARISH" ? "↓" : "—";
}

function formatDirection(value: string) {
  return value.replaceAll("_", " ").toLowerCase().replace(/\b\w/g, (letter) => letter.toUpperCase());
}

function tone(value: number | null | undefined) {
  if (value == null || value === 0) return "";
  return value > 0 ? "positive-text" : "negative";
}

export default App;
