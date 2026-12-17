import { useState } from "react";
import { AlertTriangle, ChevronDown, ChevronUp, FileText } from "lucide-react";
import type { FailedBeforeWarning, GroupedIncident } from "../types";

interface FailedBeforeBannerProps {
  warnings: FailedBeforeWarning[];
  recalledIncidents: GroupedIncident[];
}

export function FailedBeforeBanner({
  warnings,
  recalledIncidents,
}: FailedBeforeBannerProps) {
  const [expandedIds, setExpandedIds] = useState<Record<string, boolean>>({});

  if (warnings.length === 0) {
    return null;
  }

  function toggle(id: string) {
    setExpandedIds((prev) => ({ ...prev, [id]: !prev[id] }));
  }

  return (
    <section className="failed-before-stack" aria-label="Failed Before Warnings">
      {warnings.map((warning) => {
        const isOpen = Boolean(expandedIds[warning.incident_id]);
        const matchedIncident = recalledIncidents.find(
          (inc) => inc.incident_id === warning.incident_id,
        );

        return (
          <div key={warning.incident_id} className="failed-before-card">
            <button
              type="button"
              className="failed-before-trigger"
              onClick={() => toggle(warning.incident_id)}
              aria-expanded={isOpen}
            >
              <div className="failed-before-header">
                <div className="failed-before-title-row">
                  <AlertTriangle className="icon-amber" size={26} />
                  <span className="shiny-badge badge-amber">FAILED BEFORE</span>
                  <span className="incident-id-pill">{warning.incident_id}</span>
                  {warning.service && (
                    <span className="service-pill">{warning.service}</span>
                  )}
                </div>
                <span className="evidence-toggle-label">
                  {isOpen ? (
                    <>
                      Hide Evidence <ChevronUp size={20} />
                    </>
                  ) : (
                    <>
                      Click for Evidence <ChevronDown size={20} />
                    </>
                  )}
                </span>
              </div>
              <p className="failed-before-message">{warning.warning_message}</p>
            </button>

            {isOpen && (
              <div className="failed-evidence-drawer">
                <div className="evidence-grid">
                  <div>
                    <span className="evidence-label">Failed Action</span>
                    <p className="evidence-value">{warning.failed_action}</p>
                  </div>
                  <div>
                    <span className="evidence-label">Root Cause</span>
                    <p className="evidence-value">{warning.cause}</p>
                  </div>
                </div>
                {matchedIncident && matchedIncident.memory_snippets.length > 0 && (
                  <div className="evidence-snippets">
                    <span className="evidence-label">
                      <FileText size={15} /> Recalled Hindsight Evidence ({matchedIncident.memory_count} memories)
                    </span>
                    <ul>
                      {matchedIncident.memory_snippets.map((snippet, idx) => (
                        <li key={idx}>{snippet}</li>
                      ))}
                    </ul>
                  </div>
                )}
              </div>
            )}
          </div>
        );
      })}
    </section>
  );
}
