import { Plus, X } from "lucide-react";
import { forwardRef, useEffect, useMemo, useState, type FormEvent } from "react";

import { previewNaturalDate } from "../lib/dateChips";
import type { Priority, TaskSource } from "../types";
import { DatePickerChips } from "./DatePickerChips";

interface QuickCaptureProps {
  defaultSource: TaskSource;
  busy: boolean;
  onCapture: (payload: {
    title: string;
    source: TaskSource;
    dueDate: string | null;
    priority: Priority;
    parseNaturalDate: boolean;
  }) => Promise<boolean>;
}

export const QuickCapture = forwardRef<HTMLInputElement, QuickCaptureProps>(
  function QuickCapture({ defaultSource, busy, onCapture }, ref) {
    const [title, setTitle] = useState("");
    const [source, setSource] = useState<TaskSource>(defaultSource);
    const [dueDate, setDueDate] = useState("");
    const [priority, setPriority] = useState<Priority>("none");
    const [expanded, setExpanded] = useState(false);
    const [disableNaturalParse, setDisableNaturalParse] = useState(false);

    useEffect(() => {
      setSource(defaultSource);
    }, [defaultSource]);

    // Reset opt-out when user clears the input.
    useEffect(() => {
      if (!title) setDisableNaturalParse(false);
    }, [title]);

    const detected = useMemo(() => {
      if (source !== "clickup" || dueDate || disableNaturalParse) return null;
      return previewNaturalDate(title);
    }, [source, title, dueDate, disableNaturalParse]);

    const showTodoistNativeHint =
      source === "todoist" && !dueDate && !disableNaturalParse && title.trim().length > 0;

    async function handleSubmit(e: FormEvent) {
      e.preventDefault();
      const trimmed = title.trim();
      if (!trimmed || busy) return;
      const ok = await onCapture({
        title: trimmed,
        source,
        dueDate: dueDate || null,
        priority,
        parseNaturalDate: !dueDate && !disableNaturalParse,
      });
      if (ok) {
        setTitle("");
        setDueDate("");
        setPriority("none");
        setDisableNaturalParse(false);
        setExpanded(false);
      }
    }

    return (
      <form className="capture-bar" onSubmit={handleSubmit}>
        <div className="capture-row">
          <input
            ref={ref}
            type="text"
            className="capture-input"
            placeholder="Quick capture… e.g. homework today (Ctrl+K)"
            value={title}
            onChange={(e) => setTitle(e.target.value)}
            onFocus={() => setExpanded(true)}
            disabled={busy}
          />
          <button
            type="submit"
            className="primary-btn"
            disabled={!title.trim() || busy}
            title="Add task"
          >
            <Plus size={14} />
          </button>
        </div>

        {showTodoistNativeHint && (
          <div className="detected-date-pill">
            <span>Todoist Quick Add active (dates, times, p1–p4, @labels, #project)</span>
            <button
              type="button"
              title="Send literal text without Quick Add parsing"
              onClick={() => setDisableNaturalParse(true)}
            >
              <X size={11} />
            </button>
          </div>
        )}

        {detected && (
          <div className="detected-date-pill">
            <span>
              Due <strong>{detected.label}</strong> ({detected.matchedText})
            </span>
            <button
              type="button"
              title="Keep as literal text"
              onClick={() => setDisableNaturalParse(true)}
            >
              <X size={11} />
            </button>
          </div>
        )}

        {(expanded || title.length > 0) && (
          <div className="capture-meta">
            <div className="source-toggle" role="group" aria-label="Destination platform">
              <button
                type="button"
                className={source === "todoist" ? "selected" : ""}
                onClick={() => setSource("todoist")}
              >
                <span className="source-dot todoist" />
                Todoist
              </button>
              <button
                type="button"
                className={source === "clickup" ? "selected" : ""}
                onClick={() => setSource("clickup")}
              >
                <span className="source-dot clickup" />
                ClickUp
              </button>
            </div>
            <select
              className="mini-select"
              value={priority}
              onChange={(e) => setPriority(e.target.value as Priority)}
              aria-label="Priority"
            >
              <option value="none">No priority</option>
              <option value="low">Low</option>
              <option value="medium">Medium</option>
              <option value="high">High</option>
              <option value="urgent">Urgent</option>
            </select>
            <DatePickerChips value={dueDate} onChange={setDueDate} compact />
          </div>
        )}
      </form>
    );
  }
);
