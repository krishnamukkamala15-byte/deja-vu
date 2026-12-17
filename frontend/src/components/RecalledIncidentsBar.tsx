import { useState } from "react";
import { ChevronDown, ChevronUp, Database } from "lucide-react";
import type { GroupedIncident } from "../types";

interface RecalledIncidentsBarProps {
  incidents: GroupedIncident[];
}

export function RecalledIncidentsBar({ incidents }: RecalledIncidentsBarProps) {
  const [expanded, setExpanded] = useState(false);

  if (incidents.length === 0) {
    return null;
  }

  return (
    <section className="recalled-bar" aria-label="Recalled Incidents Used">
      <button
        type="button"
        className="recalled-bar-trigger"
        onClick={() => setExpanded((prev) => !prev)}
        aria-expanded={expanded}
      >
        <div className="recalled-bar-left">
          <Database className="icon-teal shrink-0" size={17} />
          <span className="recalled-bar-title">
            {incidents.length} {incidents.length === 1 ? "incident" : "incidents"} used
          </span>
          <div className="recalled-bar-chips">
            {incidents.map((inc) => (
              <span
                key={inc.incident_id}
                className={`recalled-id-chip outcome-chip-${inc.outcome.toLowerCase().replace(" ", "-")}`}
              >
                {inc.incident_id}
              </span>
            ))}
          </div>
        </div>
        <span className="recalled-bar-toggle">
          {expanded ? (
            <>
              Hide details <ChevronUp size={16} />
            </>
          ) : (
            <>
              Show details <ChevronDown size={16} />
            </>
          )}
        </span>
      </button>

      {expanded && (
        <div className="recalled-bar-grid">
          {incidents.map((inc) => (
            <div
              key={inc.incident_id}
              className={`recalled-chip outcome-${inc.outcome.toLowerCase().replace(" ", "-")}`}
            >
              <div className="recalled-chip-top">
                <div className="recalled-chip-id-group">
                  <strong>{inc.incident_id}</strong>
                  <span className={`severity-badge severity-${(inc.severity || "medium").toLowerCase()}`}>
                    {(inc.severity || "medium").toLowerCase()}
                  </span>
                </div>
                <span className="outcome-tag">{inc.outcome}</span>
              </div>
              <div className="recalled-chip-service">
                {inc.service || "unknown"} · {inc.title || "Past incident"}
              </div>
              <div className="recalled-chip-detail">
                <span>Cause:</span> {inc.cause}
              </div>
              <div className="recalled-chip-detail">
                <span>Action:</span> {inc.actions_taken}
              </div>
            </div>
          ))}
        </div>
      )}
    </section>
  );
}
