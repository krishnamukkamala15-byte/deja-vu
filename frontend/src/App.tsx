import { useEffect, useState } from "react";
import {
  Activity,
  AlertCircle,
  BrainCircuit,
  CheckCircle2,
  Database,
  FileSearch,
  ListOrdered,
  Loader2,
  RotateCcw,
  ShieldAlert,
  ShieldOff,
  Sparkles,
  XCircle,
} from "lucide-react";
import {
  compareTriage,
  fetchHealth,
  fetchStoredIncidentCount,
  recordFeedback,
} from "./api";
import { Aurora } from "./components/Aurora";
import { DecryptedText } from "./components/DecryptedText";
import { FailedBeforeBanner } from "./components/FailedBeforeBanner";
import { RecalledIncidentsBar } from "./components/RecalledIncidentsBar";
import { SpotlightCard } from "./components/SpotlightCard";
import type {
  FeedbackResponse,
  GroupedIncident,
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

const STOPWORDS = new Set([
  "the", "and", "for", "from", "with", "that", "this", "without", "only",
  "after", "before", "into", "your", "all", "are", "not", "been", "being",
  "service", "redis", "ssh", "port", "alert", "verify", "check", "enable",
]);

function extractKeywords(text: string): Set<string> {
  const words = text.toLowerCase().match(/[a-z0-9._-]{3,}/g) || [];
  return new Set(words.filter((w) => !STOPWORDS.has(w)));
}

function findMemoryStepCitation(
  stepText: string,
  citedIds: string[],
  recalledIncidents: GroupedIncident[],
  baselineSteps: string[],
): string | null {
  if (citedIds.length === 0) return null;

  for (const id of citedIds) {
    if (stepText.includes(id)) return id;
  }

  const stepLower = stepText.toLowerCase();
  const isAlreadyInBaseline = baselineSteps.some((base) => {
    const baseWords = extractKeywords(base);
    const stepWords = extractKeywords(stepLower);
    let overlap = 0;
    for (const w of stepWords) {
      if (baseWords.has(w)) overlap++;
    }
    return overlap >= 4;
  });

  if (isAlreadyInBaseline) return null;

  const citedIncidents = recalledIncidents.filter((inc) =>
    citedIds.includes(inc.incident_id),
  );

  let bestId: string | null = null;
  let bestScore = 0;
  const stepWords = extractKeywords(stepLower);

  for (const inc of citedIncidents) {
    const incWords = extractKeywords(
      `${inc.actions_taken} ${inc.cause} ${inc.title || ""}`,
    );
    let score = 0;
    for (const w of stepWords) {
      if (incWords.has(w)) score++;
    }
    if (score >= 2 && score > bestScore) {
      bestScore = score;
      bestId = inc.incident_id;
    }
  }

  return bestId;
}

function ExpandableStepItem({
  text,
  citationTag,
}: {
  text: string;
  citationTag: string | null;
}) {
  const [expanded, setExpanded] = useState(false);

  return (
    <li
      className={`step-list-item ${citationTag ? "step-memory-highlight" : ""}`}
      onClick={() => setExpanded((prev) => !prev)}
      title="Click to expand or collapse step"
    >
      <div className="step-item-body">
        <span className={expanded ? "step-text-expanded" : "step-text-clamped"}>
          {text}
        </span>
        {citationTag && <span className="memory-step-tag">{citationTag}</span>}
      </div>
    </li>
  );
}

function TriageColumn({
  title,
  subtitle,
  data,
  isMemory,
  baselineActions,
  baselineAvoid,
}: {
  title: string;
  subtitle: string;
  data: TriageResponse;
  isMemory: boolean;
  baselineActions: string[];
  baselineAvoid: string[];
}) {
  const { recommendation, recalled_incidents } = data;
  const [showAllSteps, setShowAllSteps] = useState(false);
  const visibleActions = showAllSteps
    ? recommendation.recommended_actions
    : recommendation.recommended_actions.slice(0, 5);
  const hiddenCount = Math.max(0, recommendation.recommended_actions.length - 5);

  return (
    <SpotlightCard
      className={`triage-card ${isMemory ? "triage-card-memory" : "triage-card-stateless"}`}
      spotlightColor={isMemory ? "rgba(20, 184, 166, 0.16)" : "rgba(148, 163, 184, 0.12)"}
    >
      <div className="triage-card-header">
        <div className="triage-card-title-row">
          {isMemory ? (
            <BrainCircuit className="icon-teal shrink-0" size={20} />
          ) : (
            <ShieldOff className="icon-muted shrink-0" size={20} />
          )}
          <div className="min-w-0">
            <h2>{title}</h2>
            <p className="card-subtitle">{subtitle}</p>
          </div>
        </div>
        <span className={`count-badge ${isMemory ? "badge-teal" : "badge-slate"}`}>
          {isMemory ? `${recalled_incidents.length} Recalled` : "0 Recalled"}
        </span>
      </div>

      <div className="triage-section">
        <h3 className="section-heading">
          <FileSearch size={15} /> Assessment
        </h3>
        <p className="summary-text">{recommendation.summary}</p>
      </div>

      <div className="triage-section">
        <div className="section-heading-row">
          <h3 className="section-heading">
            <ListOrdered size={15} /> Recommended Actions
          </h3>
          {hiddenCount > 0 && (
            <button
              type="button"
              className="inline-expand-btn"
              onClick={() => setShowAllSteps((prev) => !prev)}
            >
              {showAllSteps ? "Show fewer" : `+${hiddenCount} more`}
            </button>
          )}
        </div>
        <ol className="numbered-action-list">
          {visibleActions.map((action, idx) => {
            const tag = isMemory
              ? findMemoryStepCitation(
                  action,
                  recommendation.cited_incident_ids,
                  recalled_incidents,
                  baselineActions,
                )
              : null;
            return <ExpandableStepItem key={idx} text={action} citationTag={tag} />;
          })}
        </ol>
      </div>

      <div className="triage-section">
        <div className="avoid-box">
          <h3 className="section-heading heading-amber">
            <ShieldAlert size={15} /> Avoid Actions
          </h3>
          {recommendation.avoid_actions.length > 0 ? (
            <ul className="avoid-list">
              {recommendation.avoid_actions.map((action, idx) => {
                const tag = isMemory
                  ? findMemoryStepCitation(
                      action,
                      recommendation.cited_incident_ids,
                      recalled_incidents,
                      baselineAvoid,
                    )
                  : null;
                return <ExpandableStepItem key={idx} text={action} citationTag={tag} />;
              })}
            </ul>
          ) : (
            <p className="muted-note">No avoid actions flagged.</p>
          )}
        </div>
      </div>
    </SpotlightCard>
  );
}

export function App() {
  const [health, setHealth] = useState<HealthResponse | null>(null);
  const [healthError, setHealthError] = useState<string | null>(null);
  const [storedCount, setStoredCount] = useState<number | null>(null);

  const [alertText, setAlertText] = useState(SAMPLE_ALERTS[0].text);
  const [serviceHint, setServiceHint] = useState(SAMPLE_ALERTS[0].service);
  const [actionTaken, setActionTaken] = useState("");

  const [loading, setLoading] = useState(false);
  const [feedbackLoading, setFeedbackLoading] = useState<OutcomeType | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [result, setResult] = useState<TriageCompareResponse | null>(null);
  const [runKey, setRunKey] = useState(0);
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

    fetchStoredIncidentCount()
      .then((count) => setStoredCount(count))
      .catch(() => setStoredCount(null));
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
      setRunKey((prev) => prev + 1);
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
      <div className="aurora-layer" aria-hidden="true">
        <Aurora
          colorStops={["#0c2d48", "#14b8a6", "#f59e0b"]}
          amplitude={0.5}
          blend={0.55}
          speed={0.35}
        />
      </div>

      <header className="topbar">
        <div className="brand">
          <ShieldAlert className="icon-amber shrink-0" size={22} />
          <div className="brand-text">
            <h1>
              <DecryptedText
                text="Déjà Vu"
                speed={42}
                sequential={true}
                animateOn="view"
              />
            </h1>
            <span className="brand-sep">·</span>
            <p>On-Call Security Memory</p>
          </div>
        </div>

        <div className="status-cluster">
          {storedCount !== null && (
            <span className="status-pill">
              <Database size={14} /> {storedCount} Stored Incidents
            </span>
          )}
          {health ? (
            <span
              className={`status-pill ${health.hindsight_connected ? "status-ok" : "status-warn"}`}
            >
              <Activity size={14} />
              {health.hindsight_connected
                ? `Hindsight · ${health.hindsight_bank_id}`
                : "Hindsight Offline"}
            </span>
          ) : healthError ? (
            <span className="status-pill status-warn">
              <AlertCircle size={14} /> Backend Offline
            </span>
          ) : (
            <span className="status-pill">
              <Activity size={14} /> Checking...
            </span>
          )}
        </div>
      </header>

      <main className="main-content">
        <section className="alert-panel" aria-label="Alert Input">
          <div className="sample-row">
            <span className="sample-label">Samples:</span>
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
              rows={2}
              value={alertText}
              onChange={(e) => setAlertText(e.target.value)}
              placeholder="Paste an incoming security alert..."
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
                  <Loader2 className="spin" size={17} /> Analyzing...
                </>
              ) : (
                <>
                  <RotateCcw size={17} /> Compare
                </>
              )}
            </button>
          </div>
        </section>

        {error && (
          <div className="error-banner" role="alert">
            <AlertCircle size={19} />
            <span>{error}</span>
          </div>
        )}

        {lastFeedback && (
          <div className="feedback-confirm-banner" role="status">
            <CheckCircle2 size={19} />
            <span>
              Saved <strong>{lastFeedback.outcome}</strong> outcome as{" "}
              <strong>{lastFeedback.incident_id}</strong> in <code>{lastFeedback.bank_id}</code>{" "}
              and reran this alert.
            </span>
          </div>
        )}

        {loading && !result && (
          <div className="state-card loading-state">
            <Loader2 className="spin icon-teal" size={30} />
            <h3>Querying Hindsight Cloud &amp; Groq LLM...</h3>
            <p>Running stateless baseline and memory-grounded triage side by side.</p>
          </div>
        )}

        {!loading && !result && !error && (
          <section className="onboarding-strip" aria-label="How Déjà Vu Works">
            <div className="onboarding-header">
              <div className="onboarding-title">
                <Sparkles className="icon-teal" size={19} />
                <h3>How Déjà Vu Works</h3>
              </div>
              {storedCount !== null && (
                <span className="stored-count-pill">
                  <Database size={14} /> {storedCount} incidents loaded from API
                </span>
              )}
            </div>

            <div className="three-step-grid">
              <div className="step-card">
                <span className="step-num step-amber">1</span>
                <div>
                  <h4>Alert</h4>
                  <p>Pick a sample or paste a live security alert above.</p>
                </div>
              </div>
              <div className="step-card">
                <span className="step-num step-teal">2</span>
                <div>
                  <h4>Recall</h4>
                  <p>Hindsight retrieves matching past fixes, failures, and false positives.</p>
                </div>
              </div>
              <div className="step-card">
                <span className="step-num step-teal">3</span>
                <div>
                  <h4>Learn</h4>
                  <p>Record the outcome so future on-call responders avoid failed fixes.</p>
                </div>
              </div>
            </div>
          </section>
        )}

        {result && (
          <div key={runKey} className="results-animate-once">
            <FailedBeforeBanner
              warnings={result.with_memory.failed_before_warnings}
              recalledIncidents={result.with_memory.recalled_incidents}
            />

            <section className="comparison-grid" aria-label="Triage Comparison">
              <TriageColumn
                title="Without Memory"
                subtitle="Stateless LLM · No past incidents"
                data={result.without_memory}
                isMemory={false}
                baselineActions={result.without_memory.recommendation.recommended_actions}
                baselineAvoid={result.without_memory.recommendation.avoid_actions}
              />
              <TriageColumn
                title="With Hindsight Memory"
                subtitle={`Grounded in ${result.with_memory.bank_id || "Hindsight"}`}
                data={result.with_memory}
                isMemory={true}
                baselineActions={result.without_memory.recommendation.recommended_actions}
                baselineAvoid={result.without_memory.recommendation.avoid_actions}
              />
            </section>

            <RecalledIncidentsBar incidents={result.with_memory.recalled_incidents} />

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
                    <Loader2 className="spin" size={17} />
                  ) : (
                    <CheckCircle2 size={17} />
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
                    <Loader2 className="spin" size={17} />
                  ) : (
                    <XCircle size={17} />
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
                    <Loader2 className="spin" size={17} />
                  ) : (
                    <AlertCircle size={17} />
                  )}
                  False positive
                </button>
              </div>
            </section>
          </div>
        )}
      </main>
    </div>
  );
}

export default App;
