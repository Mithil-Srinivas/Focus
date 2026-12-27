import { Check, ExternalLink, X } from "lucide-react";
import { useEffect, useState } from "react";

import { formatDueTimeDetail } from "../lib/format";
import type { Priority, Task, UpdateTaskPayload } from "../types";
import { DatePickerChips } from "./DatePickerChips";

interface TaskDetailPanelProps {
  task: Task;
  busy: boolean;
  conflictTask: Task | null;
  errorMessage: string | null;
  onClose: () => void;
  onSave: (taskId: string, payload: UpdateTaskPayload) => Promise<void>;
  onComplete: (task: Task) => Promise<void>;
  onOpenExternal: (url: string) => void;
  onAcceptConflictTask: (latest: Task) => void;
}

export function TaskDetailPanel({
  task,
  busy,
  conflictTask,
  errorMessage,
  onClose,
  onSave,
  onComplete,
  onOpenExternal,
  onAcceptConflictTask,
}: TaskDetailPanelProps) {
  const [title, setTitle] = useState(task.title);
  const [description, setDescription] = useState(task.description ?? "");
  const [priority, setPriority] = useState<Priority>(task.priority);
  const [dueDate, setDueDate] = useState(task.due_date ?? "");
  const [labelsInput, setLabelsInput] = useState(task.labels.join(", "));

  useEffect(() => {
    setTitle(task.title);
    setDescription(task.description ?? "");
    setPriority(task.priority);
    setDueDate(task.due_date ?? "");
    setLabelsInput(task.labels.join(", "));
  }, [task]);

  async function handleSave() {
    const payload: UpdateTaskPayload = {
      expected_version: task.version,
    };
    if (title.trim() && title.trim() !== task.title) {
      payload.title = title.trim();
    }
    if (description !== (task.description ?? "")) {
      payload.description = description;
    }
    if (priority !== task.priority) {
      payload.priority = priority;
    }
    if (dueDate !== (task.due_date ?? "")) {
      if (dueDate) {
        payload.due_date = dueDate;
      } else {
        payload.clear_due = true;
      }
    }
    if (task.source === "todoist") {
      const nextLabels = labelsInput
        .split(",")
        .map((s) => s.trim())
        .filter(Boolean);
      if (nextLabels.join(",") !== task.labels.join(",")) {
        payload.labels = nextLabels;
      }
    }
    await onSave(task.id, payload);
  }

  return (
    <div className="overlay" role="dialog" aria-label="Task details">
      <div className="overlay-header">
        <span className="source-badge">
          <span className={`source-dot ${task.source}`} />
          {task.source === "todoist" ? "Todoist Task" : "ClickUp Task"}
          {task.project_name ? ` · ${task.project_name}` : ""}
        </span>
        <div className="titlebar-actions">
          {task.external_url && (
            <button
              type="button"
              className="icon-btn"
              title="Open original task"
              onClick={() => onOpenExternal(task.external_url!)}
            >
              <ExternalLink size={14} />
            </button>
          )}
          <button type="button" className="icon-btn" onClick={onClose} title="Close (Esc)">
            <X size={15} />
          </button>
        </div>
      </div>

      {conflictTask && (
        <div className="banner warn">
          <span>This task changed on the server (v{conflictTask.version}).</span>
          <button type="button" onClick={() => onAcceptConflictTask(conflictTask)}>
            Load latest
          </button>
        </div>
      )}

      {errorMessage && !conflictTask && (
        <div className="banner danger">
          <span>{errorMessage}</span>
        </div>
      )}

      <div className="overlay-body">
        <div className="field">
          <label htmlFor="detail-title">Title</label>
          <input
            id="detail-title"
            type="text"
            value={title}
            onChange={(e) => setTitle(e.target.value)}
          />
        </div>

        <div className="field">
          <label htmlFor="detail-desc">Description</label>
          <textarea
            id="detail-desc"
            value={description}
            onChange={(e) => setDescription(e.target.value)}
            placeholder="No description"
          />
        </div>

        <div className="field">
          <label>Due date</label>
          <DatePickerChips value={dueDate} onChange={setDueDate} />
          {formatDueTimeDetail(task) && (
            <span style={{ fontSize: 11, color: "var(--text-muted)", marginTop: 2 }}>
              Scheduled time: {formatDueTimeDetail(task)}
            </span>
          )}
        </div>

        <div className="field">
          <label htmlFor="detail-prio">Priority</label>
          <select
            id="detail-prio"
            value={priority}
            onChange={(e) => setPriority(e.target.value as Priority)}
          >
            <option value="none">None</option>
            <option value="low">Low</option>
            <option value="medium">Medium</option>
            <option value="high">High</option>
            <option value="urgent">Urgent</option>
          </select>
        </div>

        {task.source === "todoist" && (
          <div className="field">
            <label htmlFor="detail-labels">Labels (comma-separated)</label>
            <input
              id="detail-labels"
              type="text"
              value={labelsInput}
              onChange={(e) => setLabelsInput(e.target.value)}
              placeholder="university, exam"
            />
          </div>
        )}

        <div className="field" style={{ fontSize: 11, color: "var(--text-faint)" }}>
          <span>External ID: {task.external_id}</span>
          <span>Version: v{task.version}</span>
          {task.status_label && <span>Status: {task.status_label}</span>}
        </div>
      </div>

      <div className="overlay-footer">
        <button
          type="button"
          className="ghost-btn"
          disabled={busy}
          onClick={() => onComplete(task)}
        >
          <Check size={14} />
          Complete
        </button>
        <div style={{ display: "flex", gap: 6 }}>
          <button type="button" className="ghost-btn" onClick={onClose}>
            Cancel
          </button>
          <button
            type="button"
            className="primary-btn"
            disabled={busy || !title.trim()}
            onClick={handleSave}
          >
            {busy ? "Saving…" : "Save changes"}
          </button>
        </div>
      </div>
    </div>
  );
}
