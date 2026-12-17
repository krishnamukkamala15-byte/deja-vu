import { useState } from "react";
import { AlertTriangle, ChevronDown, ChevronUp, FileText } from "lucide-react";
import type { FailedBeforeWarning, GroupedIncident } from "../types";

interface FailedBeforeBannerProps {
  warnings: FailedBeforeWarning[];
  recalledIncidents: GroupedIncident[];
}

function cleanFieldText(value: string): string {
  return value
    .replace(/\s*\|\s*Where:[^|]*/gi, "")
    .replace(/\s*\|\s*When:[^|]*/gi, "")
    .replace(/\s+/g, " ")
    .trim();
}

function toGerundPhrase(action: string): string {
  const cleaned = cleanFieldText(action)
    .replace(/\([^)]*\)/g, "")
    .replace(/\s+/g, " ")
    .replace(/\.$/, "")
    .trim();

  const gerundMap: Record<string, string> = {
    Restarted: "restarting",
    Disabled: "disabling",
    Increased: "increasing",
    Rewrote: "rewriting",
    Rebooted: "rebooting",
    Ran: "running",
    Deleted: "deleting",
  };

  const firstWord = cleaned.split(" ")[0] || "";
  if (gerundMap[firstWord]) {
    return `${gerundMap[firstWord]}${cleaned.slice(firstWord.length)}`;
  }
  return cleaned ? `${cleaned[0].toLowerCase()}${cleaned.slice(1)}` : "";
}

function formatFailedHeadline(warning: FailedBeforeWarning): string {
  const phrase = toGerundPhrase(warning.failed_action);
  const compact = phrase.length > 84 ? `${phrase.slice(0, 81).trim()}…` : phrase;
  return `Already tried and failed (${warning.incident_id}): ${compact}`;
}

function dedupeSnippets(
  snippets: string[],
  cause: string,
  failedAction: string,
): string[] {
  const seen = new Set<string>([
    cause.toLowerCase(),
    failedAction.toLowerCase(),
  ]);
  const unique: string[] = [];

  for (const raw of snippets) {
    const cleaned = cleanFieldText(raw);
    const key = cleaned.toLowerCase();
    if (!cleaned || seen.has(key)) continue;
    seen.add(key);
    unique.push(cleaned);
  }
  return unique;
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
        const cleanCause = cleanFieldText(warning.cause);
        const cleanAction = cleanFieldText(warning.failed_action);
        const headline = formatFailedHeadline(warning);
        const uniqueSnippets = matchedIncident
          ? dedupeSnippets(matchedIncident.memory_snippets, cleanCause, cleanAction)
          : [];

        return (
          <div key={warning.incident_id} className="failed-before-card">
            <button
              type="button"
              className="failed-before-trigger"
              onClick={() => toggle(warning.incident_id)}
              aria-expanded={isOpen}
            >
              <div className="failed-before-row">
                <div className="failed-before-left">
                  <AlertTriangle className="icon-amber shrink-0" size={20} />
                  <span className="failed-before-oneline">{headline}</span>
                </div>
                <span className="evidence-toggle-label">
                  {isOpen ? (
                    <>
                      Hide Evidence <ChevronUp size={17} />
                    </>
                  ) : (
                    <>
                      Evidence <ChevronDown size={17} />
                    </>
                  )}
                </span>
              </div>
            </button>

            {isOpen && (
              <div className="failed-evidence-drawer">
                <div className="evidence-grid">
                  <div>
                    <span className="evidence-label">Cause</span>
                    <p className="evidence-value">{cleanCause}</p>
                  </div>
                  <div>
                    <span className="evidence-label">Full Action Taken</span>
                    <p className="evidence-value">{cleanAction}</p>
                  </div>
                </div>
                {uniqueSnippets.length > 0 && (
                  <div className="evidence-snippets">
                    <span className="evidence-label">
                      <FileText size={14} /> Hindsight Evidence ({matchedIncident?.memory_count ?? uniqueSnippets.length} memories)
                    </span>
                    <ul>
                      {uniqueSnippets.map((snippet, idx) => (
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
