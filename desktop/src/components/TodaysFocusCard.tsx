import { ExternalLink, RefreshCw, Sparkles } from "lucide-react";

import type { DailyPlanResponse, Recommendation } from "../types";

interface TodaysFocusCardProps {
  plan: DailyPlanResponse | null;
  busy: boolean;
  onRefresh: () => void;
  onFeedback: (recId: string, decision: "yes" | "no") => void;
  onOpenExternal: (url: string) => void;
}

function RecommendationItem({
  rec,
  busy,
  onFeedback,
  onOpenExternal,
}: {
  rec: Recommendation;
  busy: boolean;
  onFeedback: (recId: string, decision: "yes" | "no") => void;
  onOpenExternal: (url: string) => void;
}) {
  return (
    <div className="focus-rec-item">
      <div className="focus-rec-head">
        <div className="focus-rec-title">{rec.title}</div>
        {rec.associated_task_url && (
          <button
            type="button"
            className="icon-btn"
            title="Open associated task"
            onClick={() => onOpenExternal(rec.associated_task_url!)}
          >
            <ExternalLink size={12} />
          </button>
        )}
      </div>
      <div className="focus-rec-reason">{rec.reason}</div>
      <div className="focus-rec-footer">
        <div className="focus-rec-tags">
          {rec.associated_learning_goal_name && (
            <span className="project-chip">{rec.associated_learning_goal_name}</span>
          )}
          {rec.estimated_effort && (
            <span className="project-chip">· {rec.estimated_effort}</span>
          )}
        </div>
        <div className="focus-rec-actions">
          <button
            type="button"
            className="focus-btn yes"
            disabled={busy}
            onClick={() => onFeedback(rec.id, "yes")}
          >
            Yes
          </button>
          <button
            type="button"
            className="focus-btn no"
            disabled={busy}
            onClick={() => onFeedback(rec.id, "no")}
          >
            No
          </button>
        </div>
      </div>
    </div>
  );
}

export function TodaysFocusCard({
  plan,
  busy,
  onRefresh,
  onFeedback,
  onOpenExternal,
}: TodaysFocusCardProps) {
  if (!plan) return null;
  const allPending = [
    ...(plan.primary_recommendation ? [plan.primary_recommendation] : []),
    ...plan.secondary_recommendations,
  ];
  const mandatoryCount = plan.mandatory_tasks.length;
  const hasAny =
    mandatoryCount > 0 || allPending.length > 0 || plan.accepted_today.length > 0;

  return (
    <section className="section">
      <div className="section-header">
        <span className="section-title">
          <Sparkles size={11} />
          Today&apos;s Focus
          {plan.source === "llm" && <span className="focus-origin">local AI</span>}
        </span>
        <button
          type="button"
          className="icon-btn"
          title="Refresh suggestion"
          disabled={busy || plan.status === "generating"}
          onClick={onRefresh}
        >
          <RefreshCw size={12} className={busy || plan.status === "generating" ? "spin" : ""} />
        </button>
      </div>

      {!hasAny ? (
        <div className="empty-note">
          No suggestion yet — tap refresh above.
        </div>
      ) : (
        <div className="focus-card">
          {mandatoryCount > 0 && (
            <div className="focus-mandatory-line">
              <strong>Do first:</strong>{" "}
              {mandatoryCount === 1
                ? `${plan.mandatory_tasks[0].title}`
                : `${mandatoryCount} due/overdue obligations`}
              {allPending.length > 0 ? " — then consider:" : ""}
            </div>
          )}

          {allPending.map((rec) => (
            <RecommendationItem
              key={rec.id}
              rec={rec}
              busy={busy}
              onFeedback={onFeedback}
              onOpenExternal={onOpenExternal}
            />
          ))}

          {plan.accepted_today.length > 0 && (
            <div className="focus-accepted-row">
              {plan.accepted_today.map((rec) => (
                <button
                  key={rec.id}
                  type="button"
                  className="date-chip selected"
                  onClick={() => {
                    if (rec.associated_task_url) onOpenExternal(rec.associated_task_url);
                  }}
                  title={rec.reason}
                >
                  ✓ {rec.title}
                </button>
              ))}
            </div>
          )}
        </div>
      )}
    </section>
  );
}
