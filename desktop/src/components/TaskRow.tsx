import { Check, ExternalLink } from "lucide-react";

import { formatDueBadge } from "../lib/format";
import type { Task } from "../types";

interface TaskRowProps {
  task: Task;
  isOverdue?: boolean;
  busy?: boolean;
  showSource?: boolean;
  onComplete: (task: Task) => void;
  onOpenDetails: (task: Task) => void;
  onOpenExternal: (url: string) => void;
}

export function TaskRow({
  task,
  isOverdue = false,
  busy = false,
  showSource = true,
  onComplete,
  onOpenDetails,
  onOpenExternal,
}: TaskRowProps) {
  const due = formatDueBadge(task);

  return (
    <div
      className={`task-row${busy ? " busy" : ""}`}
      onClick={() => onOpenDetails(task)}
      role="button"
      tabIndex={0}
      onKeyDown={(e) => {
        if (e.key === "Enter" || e.key === " ") {
          e.preventDefault();
          onOpenDetails(task);
        }
      }}
    >
      <button
        type="button"
        className={`check-btn prio-${task.priority}`}
        title="Mark task complete"
        aria-label={`Complete ${task.title}`}
        onClick={(e) => {
          e.stopPropagation();
          onComplete(task);
        }}
      >
        <Check size={11} strokeWidth={3} />
      </button>

      <div className="task-main">
        <div className="task-title">{task.title}</div>
        <div className="task-meta">
          {showSource && (
            <span className="source-badge">
              <span className={`source-dot ${task.source}`} />
              {task.source === "todoist" ? "Todoist" : "ClickUp"}
            </span>
          )}
          {due && (
            <span className={`due-chip${isOverdue ? " overdue" : ""}`}>{due}</span>
          )}
          {task.project_name && (
            <span className="project-chip">{task.project_name}</span>
          )}
          {task.status_label && task.source === "clickup" && (
            <span className="project-chip">· {task.status_label}</span>
          )}
        </div>
      </div>

      {task.external_url && (
        <button
          type="button"
          className="icon-btn"
          title={`Open in ${task.source === "todoist" ? "Todoist" : "ClickUp"}`}
          onClick={(e) => {
            e.stopPropagation();
            onOpenExternal(task.external_url!);
          }}
        >
          <ExternalLink size={13} />
        </button>
      )}
    </div>
  );
}
