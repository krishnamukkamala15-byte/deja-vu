import { useEffect, useState } from "react";
import {
  Activity,
  AlertCircle,
  BrainCircuit,
  CheckCircle2,
  Database,
  Loader2,
  RotateCcw,
  ShieldAlert,
  ShieldOff,
  XCircle,
} from "lucide-react";
import { compareTriage, fetchHealth, recordFeedback } from "./api";
import { FailedBeforeBanner } from "./components/FailedBeforeBanner";
import { SpotlightCard } from "./components/SpotlightCard";
import type {
  FeedbackResponse,
  HealthResponse,
  OutcomeType,
  TriageCompareResponse,
  TriageResponse,
} from "./types";

const SAMPLE_ALERTS = [
  {
    label: "Redis FLUSHALL (cache-prod-02)",
    service: "cache-prod-02",
    text: "Sudden Redis cache miss spike (99%) and INFO keyspace=0 on cache-prod-02; suspicious connection on port 6379 from external IP 45.155.205.91.",
  },
  {
    label: "SSH Brute Force (bastion-prod-01)",
    service: "bastion-prod-01",
    text: "400 failed SSH logins from one IP targeting root on bastion-prod-01.",
  },
  {
    label: "S3 Outbound Spike (analytics-worker-03)",
    service: "analytics-worker-03",
    text: "Anomalous 84 GB S3 GetObject spike at 02:10 UTC from analytics-worker-03 to external warehouse endpoint.",
  },
];

function TriageColumn({
  title,
  subtitle,
  data,
  isMemory,
}: {
  title: string;
  subtitle: string;
  data: TriageResponse;
  isMemory: boolean;
}) {
  const { recommendation, recalled_incidents } = data;

  return (
    <SpotlightCard
      className={`triage-card ${isMemory ? "triage-card-memory" : "triage-card-stateless"}`}
      spotlightColor={isMemory ? "rgba(20, 184, 166, 0.16)" : "rgba(148, 163, 184, 0.12)"}
    >
      <div className="triage-card-header">
        <div className="triage-card-title-row">
          {isMemory ? (
            <BrainCircuit className="icon-teal" size={24} />
          ) : (
            <ShieldOff className="icon-muted" size={24} />
          )}
          <div>
            <h2>{title}</h2>
            <p className="card-subtitle">{subtitle}</p>
          </div>
        </div>
        <span className={`shiny-badge ${isMemory ? "badge-teal" : "badge-slate"}`}>
          {isMemory ? `${recalled_incidents.length} Recalled` : "0 Recalled"}
        </span>
      </div>

      {isMemory && (
        <div className="recalled-strip">
          {recalled_incidents.length === 0 ? (
            <p className="muted-note">No matching past incidents recalled for this alert.</p>
          ) : (
            recalled_incidents.map((inc) => (
              <div
                key={inc.incident_id}
                className={`recalled-chip outcome-${inc.outcome.toLowerCase().replace(" ", "-")}`}
              >
                <div className="recalled-chip-top">
                  <strong>{inc.incident_id}</strong>
                  <span className="outcome-tag">{inc.outcome}</span>
                </div>
                <div className="recalled-chip-service">
                  {inc.service || "unknown"} · {inc.title || "Past incident"}
                </div>
                <div className="recalled-chip-detail">
                  <span>Action:</span> {inc.actions_taken}
                </div>
              </div>
            ))
          )}
        </div>
      )}

      <div className="triage-section">
        <h3>Assessment</h3>
        <p className="summary-text">{recommendation.summary}</p>
      </div>

      <div className="triage-section">
        <h3>Recommended Actions</h3>
        <ul className="action-list">
          {recommendation.recommended_actions.map((action, idx) => (
            <li key={idx}>{action}</li>
          ))}
        </ul>
      </div>

      {recommendation.avoid_actions.length > 0 && (
        <div className="triage-section">
          <h3 className="heading-amber">Actions to Avoid</h3>
          <ul className="action-list avoid-list">
            {recommendation.avoid_actions.map((action, idx) => (
              <li key={idx}>{action}</li>
            ))}
          </ul>
        </div>
      )}

      <div className="triage-section">
        <h3>Reasoning & Citations</h3>
        <p className="reasoning-text">{recommendation.reasoning}</p>
        <div className="citation-row">
          <span className="citation-label">Cited:</span>
          {recommendation.cited_incident_ids.length > 0 ? (
            recommendation.cited_incident_ids.map((id) => (
              <span key={id} className="citation-pill">
                {id}
              </span>
            ))
          ) : (
            <span className="muted-note">None</span>
          )}
        </div>
      </div>
    </SpotlightCard>
  );
}

export function App() {
  const [health, setHealth] = useState<HealthResponse | null>(null);
  const [healthError, setHealthError] = useState<string | null>(null);

  const [alertText, setAlertText] = useState(SAMPLE_ALERTS[0].text);
  const [serviceHint, setServiceHint] = useState(SAMPLE_ALERTS[0].service);
  const [actionTaken, setActionTaken] = useState("");

  const [loading, setLoading] = useState(false);
  const [feedbackLoading, setFeedbackLoading] = useState<OutcomeType | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [result, setResult] = useState<TriageCompareResponse | null>(null);
  const [lastFeedback, setLastFeedback] = useState<FeedbackResponse | null>(null);

  useEffect(() => {
    fetchHealth()
      .then((data) => {
        setHealth(data);
        setHealthError(null);
      })
      .catch((err: unknown) => {
        setHealthError(err instanceof Error ? err.message : "Unable to reach backend");
      });
  }, []);

  async function runCompare(targetAlert = alertText) {
    const trimmed = targetAlert.trim();
    if (!trimmed) {
      setError("Please enter or select a security alert before running triage.");
      return;
    }

    setLoading(true);
    setError(null);
    try {
      const data = await compareTriage(trimmed);
      setResult(data);
      if (!actionTaken.trim() && data.with_memory.recommendation.recommended_actions.length > 0) {
        setActionTaken(data.with_memory.recommendation.recommended_actions[0]);
      }
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Failed to run triage comparison");
    } finally {
      setLoading(false);
    }
  }

  async function handleRecordOutcome(outcome: OutcomeType) {
    const trimmedAlert = alertText.trim();
    const trimmedAction = actionTaken.trim();
    if (!trimmedAlert || !trimmedAction) {
      setError("Both alert text and applied fix are required to record feedback.");
      return;
    }

    setFeedbackLoading(outcome);
    setError(null);
    try {
      const fb = await recordFeedback({
        alert_text: trimmedAlert,
        action_taken: trimmedAction,
        outcome,
        service: serviceHint.trim() || undefined,
      });
      setLastFeedback(fb);
      await runCompare(trimmedAlert);
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Failed to record feedback");
    } finally {
      setFeedbackLoading(null);
    }
  }

  return (
    <div className="app-shell">
      <div className="aurora-backdrop" aria-hidden="true" />

      <header className="topbar">
        <div className="brand">
          <ShieldAlert className="icon-amber" size={30} />
          <div>
            <h1>Déjà Vu</h1>
            <p>On-Call Security Triage with Hindsight Memory</p>
          </div>
        </div>

        <div className="status-cluster">
          {health ? (
            <span
              className={`status-pill ${health.hindsight_connected ? "status-ok" : "status-warn"}`}
            >
              <Database size={16} />
              {health.hindsight_connected
                ? `Hindsight Connected · ${health.hindsight_bank_id}`
                : "Hindsight Disconnected"}
            </span>
          ) : healthError ? (
            <span className="status-pill status-warn">
              <AlertCircle size={16} /> Backend Offline
            </span>
          ) : (
            <span className="status-pill">
              <Activity size={16} /> Checking Backend...
            </span>
          )}
        </div>
      </header>

      <main className="main-content">
        <section className="alert-panel" aria-label="Alert Input">
          <div className="sample-row">
            <span className="sample-label">Sample Alerts:</span>
            <div className="sample-buttons">
              {SAMPLE_ALERTS.map((sample) => {
                const isSelected = alertText === sample.text;
                return (
                  <button
                    key={sample.label}
                    type="button"
                    className={`sample-btn ${isSelected ? "sample-btn-active" : ""}`}
                    onClick={() => {
                      setAlertText(sample.text);
                      setServiceHint(sample.service);
                      setActionTaken("");
                      setError(null);
                    }}
                  >
                    {sample.label}
                  </button>
                );
              })}
            </div>
          </div>

          <div className="input-row">
            <textarea
              className="alert-textarea"
              rows={3}
              value={alertText}
              onChange={(e) => setAlertText(e.target.value)}
              placeholder="Paste an incoming security alert (e.g., 400 failed SSH logins from one IP)..."
              aria-label="Security alert text"
            />
            <button
              type="button"
              className="primary-btn"
              onClick={() => runCompare()}
              disabled={loading || feedbackLoading !== null}
            >
              {loading ? (
                <>
                  <Loader2 className="spin" size={20} /> Analyzing...
                </>
              ) : (
                <>
                  <RotateCcw size={20} /> Compare Triage
                </>
              )}
            </button>
          </div>
        </section>

        {error && (
          <div className="error-banner" role="alert">
            <AlertCircle size={22} />
            <span>{error}</span>
          </div>
        )}

        {lastFeedback && (
          <div className="feedback-confirm-banner" role="status">
            <CheckCircle2 size={20} />
            <span>
              Recorded <strong>{lastFeedback.outcome}</strong> outcome as{" "}
              <strong>{lastFeedback.incident_id}</strong> in <code>{lastFeedback.bank_id}</code>{" "}
              and reran triage.
            </span>
          </div>
        )}

        {loading && !result && (
          <div className="state-card loading-state">
            <Loader2 className="spin icon-teal" size={34} />
            <h3>Querying Hindsight Cloud &amp; Groq LLM...</h3>
            <p>Running stateless baseline and memory-grounded triage side by side.</p>
          </div>
        )}

        {!loading && !result && !error && (
          <div className="state-card empty-state">
            <BrainCircuit className="icon-teal" size={38} />
            <h3>Ready to Triage</h3>
            <p>
              Select one of the 3 sample alerts above or paste your own alert, then click{" "}
              <strong>Compare Triage</strong> to see the stateless answer vs. Hindsight memory.
            </p>
          </div>
        )}

        {result && (
          <>
            <FailedBeforeBanner
              warnings={result.with_memory.failed_before_warnings}
              recalledIncidents={result.with_memory.recalled_incidents}
            />

            <section className="comparison-grid" aria-label="Triage Comparison">
              <TriageColumn
                title="Without Memory"
                subtitle="Stateless LLM only · No past incidents"
                data={result.without_memory}
                isMemory={false}
              />
              <TriageColumn
                title="With Hindsight Memory"
                subtitle={`Grounded in ${result.with_memory.bank_id || "Hindsight"}`}
                data={result.with_memory}
                isMemory={true}
              />
            </section>

            <section className="feedback-panel" aria-label="Record Outcome and Rerun">
              <div className="feedback-panel-header">
                <h3>Record Applied Fix &amp; Outcome</h3>
                <p>
                  Retains this fix in Hindsight with a new incident ID and immediately reruns the
                  alert.
                </p>
              </div>

              <div className="feedback-inputs">
                <input
                  type="text"
                  className="feedback-input"
                  value={actionTaken}
                  onChange={(e) => setActionTaken(e.target.value)}
                  placeholder="Describe the fix applied (e.g., Restarted Redis without changing bind address)"
                  aria-label="Fix applied"
                />
                <input
                  type="text"
                  className="feedback-service-input"
                  value={serviceHint}
                  onChange={(e) => setServiceHint(e.target.value)}
                  placeholder="Service (e.g., cache-prod-02)"
                  aria-label="Service name"
                />
              </div>

              <div className="outcome-buttons">
                <button
                  type="button"
                  className="outcome-btn btn-resolved"
                  disabled={loading || feedbackLoading !== null}
                  onClick={() => handleRecordOutcome("Resolved")}
                >
                  {feedbackLoading === "Resolved" ? (
                    <Loader2 className="spin" size={18} />
                  ) : (
                    <CheckCircle2 size={18} />
                  )}
                  Resolved
                </button>

                <button
                  type="button"
                  className="outcome-btn btn-failed"
                  disabled={loading || feedbackLoading !== null}
                  onClick={() => handleRecordOutcome("Failed")}
                >
                  {feedbackLoading === "Failed" ? (
                    <Loader2 className="spin" size={18} />
                  ) : (
                    <XCircle size={18} />
                  )}
                  Failed
                </button>

                <button
                  type="button"
                  className="outcome-btn btn-fp"
                  disabled={loading || feedbackLoading !== null}
                  onClick={() => handleRecordOutcome("False positive")}
                >
                  {feedbackLoading === "False positive" ? (
                    <Loader2 className="spin" size={18} />
                  ) : (
                    <AlertCircle size={18} />
                  )}
                  False positive
                </button>
              </div>
            </section>
          </>
        )}
      </main>
    </div>
  );
}

export default App;
