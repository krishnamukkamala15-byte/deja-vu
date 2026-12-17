export type OutcomeType = "Resolved" | "Failed" | "False positive";

export interface HealthResponse {
  status: "ok" | "degraded";
  hindsight_base_url: string;
  hindsight_bank_id: string;
  hindsight_connected: boolean;
  hindsight_version: string | null;
  hindsight_error: string | null;
}

export interface GroupedIncident {
  incident_id: string;
  title: string | null;
  service: string | null;
  severity: string | null;
  cause: string;
  actions_taken: string;
  outcome: string;
  relevance_rank: number;
  memory_count: number;
  memory_snippets: string[];
}

export interface FailedBeforeWarning {
  incident_id: string;
  service: string | null;
  failed_action: string;
  cause: string;
  warning_message: string;
}

export interface TriageRecommendation {
  summary: string;
  recommended_actions: string[];
  avoid_actions: string[];
  cited_incident_ids: string[];
  rejected_incident_ids: string[];
  reasoning: string;
}

export interface TriageResponse {
  use_memory: boolean;
  alert_text: string;
  bank_id: string | null;
  model: string;
  recalled_incidents: GroupedIncident[];
  failed_before_warnings: FailedBeforeWarning[];
  recommendation: TriageRecommendation;
}

export interface TriageCompareResponse {
  alert_text: string;
  without_memory: TriageResponse;
  with_memory: TriageResponse;
}

export interface FeedbackRequest {
  alert_text: string;
  action_taken: string;
  outcome: OutcomeType;
  service?: string;
}

export interface FeedbackResponse {
  status: "retained" | "skipped_duplicate";
  bank_id: string;
  incident_id: string;
  outcome: OutcomeType;
  action_taken: string;
  items_count: number;
}
