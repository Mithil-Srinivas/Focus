import { Calendar, X } from "lucide-react";
import { useRef } from "react";

import { formatShortDate, localDateIso } from "../lib/dateChips";

interface DatePickerChipsProps {
  value: string;
  onChange: (nextIso: string) => void;
  compact?: boolean;
}

export function DatePickerChips({ value, onChange, compact = false }: DatePickerChipsProps) {
  const inputRef = useRef<HTMLInputElement>(null);
  const today = localDateIso(0);
  const tomorrow = localDateIso(1);
  const nextWeek = localDateIso(7);

  function openCalendar() {
    const el = inputRef.current;
    if (!el) return;
    if (typeof el.showPicker === "function") {
      try {
        el.showPicker();
        return;
      } catch {
        // Fallback to focus/click.
      }
    }
    el.focus();
    el.click();
  }

  return (
    <div className="date-chips" role="group" aria-label="Quick due date">
      <button
        type="button"
        className={`date-chip${value === today ? " selected" : ""}`}
        onClick={() => onChange(value === today ? "" : today)}
      >
        Today
      </button>
      <button
        type="button"
        className={`date-chip${value === tomorrow ? " selected" : ""}`}
        onClick={() => onChange(value === tomorrow ? "" : tomorrow)}
      >
        Tomorrow
      </button>
      <button
        type="button"
        className={`date-chip${value === nextWeek ? " selected" : ""}`}
        onClick={() => onChange(value === nextWeek ? "" : nextWeek)}
      >
        {compact ? "+7d" : "Next week"}
      </button>
      <button
        type="button"
        className={`date-chip${
          value && value !== today && value !== tomorrow && value !== nextWeek ? " selected" : ""
        }`}
        onClick={openCalendar}
        title="Pick a custom date"
      >
        <Calendar size={11} />
        {value && value !== today && value !== tomorrow && value !== nextWeek
          ? formatShortDate(value)
          : compact
          ? "Pick"
          : "Pick date"}
      </button>
      {value && (
        <button
          type="button"
          className="date-chip clear"
          onClick={() => onChange("")}
          title="Clear due date"
          aria-label="Clear due date"
        >
          <X size={11} />
        </button>
      )}
      <input
        ref={inputRef}
        type="date"
        className="hidden-date-input"
        value={value}
        onChange={(e) => onChange(e.target.value)}
        tabIndex={-1}
        aria-hidden="true"
      />
    </div>
  );
}
