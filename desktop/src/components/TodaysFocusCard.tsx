import {
  BookOpen,
  CheckCircle2,
  ChevronDown,
  ChevronRight,
  ExternalLink,
  FolderKanban,
  RefreshCw,
  Repeat,
  Sparkles,
} from "lucide-react";
import { useState } from "react";

import type {
  DailyPlanResponse,
  Recommendation,
  RecommendationSection,
  RecommendationSectionData,
} from "../types";

interface TodaysFocusCardProps {
  plan: DailyPlanResponse | null;
  busy: boolean;
  onRefresh: () => void;
  onFeedback: (recId: string, decision: "yes" | "no") => void;
  onOpenExternal: (url: string) => void;
  onLogHabitSession: (habitId: string) => void;
  onLogLearningSession: (goalId: string, topicId: string | null) => void;
  onOpenHabits: () => void;
  onOpenLearning: () => void;
}

function RecommendationItem({
  rec,
  busy,
  onFeedback,
  onOpenExternal,
  onLogHabitSession,
  onLogLearningSession,
}: {
  rec: Recommendation;
  busy: boolean;
  onFeedback: (recId: string, decision: "yes" | "no") => void;
  onOpenExternal: (url: string) => void;
  onLogHabitSession: (habitId: string) => void;
  onLogLearningSession: (goalId: string, topicId: string | null) => void;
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
          {rec.project_doc_used && (
            <span className="project-chip" title={`Context from ClickUp Doc: ${rec.project_doc_used}`}>
              Doc
            </span>
          )}
          {rec.estimated_effort && (
            <span className="project-chip">{rec.estimated_effort}</span>
          )}
        </div>
        <div className="focus-rec-actions">
          {rec.section === "habits" && rec.associated_habit_id && (
            <button
              type="button"
              className="focus-btn log"
              disabled={busy}
              title="Record completed session"
              onClick={() => onLogHabitSession(rec.associated_habit_id!)}
            >
              <CheckCircle2 size={11} />
              Log
            </button>
          )}
          {rec.section === "learning" && rec.associated_learning_goal_id && (
            <button
              type="button"
              className="focus-btn log"
              disabled={busy}
              title="Record study session"
              onClick={() =>
                onLogLearningSession(
                  rec.associated_learning_goal_id!,
                  rec.associated_learning_topic_id
                )
              }
            >
              <CheckCircle2 size={11} />
              Log
            </button>
          )}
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

const SECTION_META: Record<
  RecommendationSection,
  { label: string; icon: typeof FolderKanban }
> = {
  tasks: { label: "Tasks", icon: FolderKanban },
  learning: { label: "Learning", icon: BookOpen },
  habits: { label: "Habits", icon: Repeat },
};

function FocusSectionBlock({
  sectionData,
  expanded,
  busy,
  onToggle,
  onFeedback,
  onOpenExternal,
  onLogHabitSession,
  onLogLearningSession,
  onManage,
}: {
  sectionData: RecommendationSectionData;
  expanded: boolean;
  busy: boolean;
  onToggle: () => void;
  onFeedback: (recId: string, decision: "yes" | "no") => void;
  onOpenExternal: (url: string) => void;
  onLogHabitSession: (habitId: string) => void;
  onLogLearningSession: (goalId: string, topicId: string | null) => void;
  onManage?: () => void;
}) {
  const meta = SECTION_META[sectionData.section];
  const Icon = meta.icon;
  const primary = sectionData.primary;
  const altCount = sectionData.alternatives.length;
  const accepted = sectionData.accepted;

  return (
    <div className="focus-pool">
      <div className="focus-pool-head">
        <button type="button" className="focus-pool-toggle" onClick={onToggle}>
          {expanded ? <ChevronDown size={12} /> : <ChevronRight size={12} />}
          <Icon size={11} />
          <span>{meta.label}</span>
          {altCount > 0 && <span className="focus-pool-count">+{altCount}</span>}
          {sectionData.source === "llm" && <span className="focus-origin">AI</span>}
        </button>
        {onManage && (
          <button type="button" className="focus-pool-manage" onClick={onManage}>
            Manage
          </button>
        )}
      </div>

      {/* Collapsed shows only 1 recommended item per section */}
      {primary ? (
        <div className="focus-pool-body">
          <RecommendationItem
            rec={primary}
            busy={busy}
            onFeedback={onFeedback}
            onOpenExternal={onOpenExternal}
            onLogHabitSession={onLogHabitSession}
            onLogLearningSession={onLogLearningSession}
          />
          {expanded &&
            sectionData.alternatives.map((alt) => (
              <RecommendationItem
                key={alt.id}
                rec={alt}
                busy={busy}
                onFeedback={onFeedback}
                onOpenExternal={onOpenExternal}
                onLogHabitSession={onLogHabitSession}
                onLogLearningSession={onLogLearningSession}
              />
            ))}
        </div>
      ) : accepted.length > 0 ? (
        <div className="focus-accepted-row">
          {accepted.map((rec) => (
            <div key={rec.id} className="focus-accepted-pill">
              <button
                type="button"
                className="date-chip selected"
                onClick={() => {
                  if (rec.associated_task_url) onOpenExternal(rec.associated_task_url);
                }}
                title={rec.reason}
              >
                ✓ {rec.title}
              </button>
              {rec.section === "habits" && rec.associated_habit_id && (
                <button
                  type="button"
                  className="focus-btn log"
                  disabled={busy}
                  onClick={() => onLogHabitSession(rec.associated_habit_id!)}
                >
                  Log
                </button>
              )}
              {rec.section === "learning" && rec.associated_learning_goal_id && (
                <button
                  type="button"
                  className="focus-btn log"
                  disabled={busy}
                  onClick={() =>
                    onLogLearningSession(
                      rec.associated_learning_goal_id!,
                      rec.associated_learning_topic_id
                    )
                  }
                >
                  Log
                </button>
              )}
            </div>
          ))}
        </div>
      ) : (
        <div className="focus-empty-line">
          {sectionData.empty_reason ?? "No suggestion right now."}
        </div>
      )}
    </div>
  );
}

export function TodaysFocusCard({
  plan,
  busy,
  onRefresh,
  onFeedback,
  onOpenExternal,
  onLogHabitSession,
  onLogLearningSession,
  onOpenHabits,
  onOpenLearning,
}: TodaysFocusCardProps) {
  const [expanded, setExpanded] = useState<Record<RecommendationSection, boolean>>({
    tasks: false,
    learning: false,
    habits: false,
  });

  if (!plan) return null;

  const tasksSection: RecommendationSectionData = plan.tasks_section ?? {
    section: "tasks",
    primary: plan.primary_recommendation,
    alternatives: plan.secondary_recommendations,
    accepted: plan.accepted_today,
    source: plan.source,
    empty_reason: null,
  };
  const learningSection: RecommendationSectionData = plan.learning_section ?? {
    section: "learning",
    primary: null,
    alternatives: [],
    accepted: [],
    source: null,
    empty_reason: "No learning goals yet.",
  };
  const habitsSection: RecommendationSectionData = plan.habits_section ?? {
    section: "habits",
    primary: null,
    alternatives: [],
    accepted: [],
    source: null,
    empty_reason: "No habits yet.",
  };

  const mandatoryCount = plan.mandatory_tasks.length;
  const toggle = (sec: RecommendationSection) =>
    setExpanded((prev) => ({ ...prev, [sec]: !prev[sec] }));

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
          title="Refresh suggestions"
          disabled={busy || plan.status === "generating"}
          onClick={onRefresh}
        >
          <RefreshCw size={12} className={busy || plan.status === "generating" ? "spin" : ""} />
        </button>
      </div>

      <div className="focus-card">
        {mandatoryCount > 0 && (
          <div className="focus-mandatory-line">
            <strong>Do first:</strong>{" "}
            {mandatoryCount === 1
              ? plan.mandatory_tasks[0].title
              : `${mandatoryCount} due/overdue obligations`}
          </div>
        )}

        <FocusSectionBlock
          sectionData={tasksSection}
          expanded={expanded.tasks}
          busy={busy}
          onToggle={() => toggle("tasks")}
          onFeedback={onFeedback}
          onOpenExternal={onOpenExternal}
          onLogHabitSession={onLogHabitSession}
          onLogLearningSession={onLogLearningSession}
        />

        <FocusSectionBlock
          sectionData={learningSection}
          expanded={expanded.learning}
          busy={busy}
          onToggle={() => toggle("learning")}
          onFeedback={onFeedback}
          onOpenExternal={onOpenExternal}
          onLogHabitSession={onLogHabitSession}
          onLogLearningSession={onLogLearningSession}
          onManage={onOpenLearning}
        />

        <FocusSectionBlock
          sectionData={habitsSection}
          expanded={expanded.habits}
          busy={busy}
          onToggle={() => toggle("habits")}
          onFeedback={onFeedback}
          onOpenExternal={onOpenExternal}
          onLogHabitSession={onLogHabitSession}
          onLogLearningSession={onLogLearningSession}
          onManage={onOpenHabits}
        />
      </div>
    </section>
  );
}
