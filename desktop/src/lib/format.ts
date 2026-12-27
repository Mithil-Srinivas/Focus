import type { Task } from "../types";

export function formatDueBadge(task: Task): string | null {
  if (task.has_due_time && task.due_datetime) {
    const dt = new Date(task.due_datetime);
    if (!Number.isNaN(dt.getTime())) {
      const today = new Date();
      today.setHours(0, 0, 0, 0);
      const day = new Date(dt.getFullYear(), dt.getMonth(), dt.getDate());
      const diffDays = Math.round((day.getTime() - today.getTime()) / 86_400_000);
      const timeStr = dt.toLocaleTimeString([], { hour: "numeric", minute: "2-digit" });
      if (diffDays === 0) return `Today · ${timeStr}`;
      if (diffDays === 1) return `Tomorrow · ${timeStr}`;
      if (diffDays === -1) return `Yesterday · ${timeStr}`;
      return `${dt.toLocaleDateString([], { month: "short", day: "numeric" })} · ${timeStr}`;
    }
  }
  if (task.due_date) {
    const [y, m, d] = task.due_date.split("-").map(Number);
    if (y && m && d) {
      const dt = new Date(y, m - 1, d);
      const today = new Date();
      today.setHours(0, 0, 0, 0);
      const diffDays = Math.round((dt.getTime() - today.getTime()) / 86_400_000);
      if (diffDays === 0) return "Today";
      if (diffDays === 1) return "Tomorrow";
      if (diffDays === -1) return "Yesterday";
      if (diffDays < -1) return `${Math.abs(diffDays)}d ago`;
      return dt.toLocaleDateString([], { month: "short", day: "numeric" });
    }
    return task.due_date;
  }
  return null;
}

export function formatDueTimeDetail(task: Task): string | null {
  if (!task.has_due_time || !task.due_datetime) return null;
  const dt = new Date(task.due_datetime);
  if (Number.isNaN(dt.getTime())) return null;
  const datePart = dt.toLocaleDateString([], {
    weekday: "short",
    month: "short",
    day: "numeric",
  });
  const timePart = dt.toLocaleTimeString([], { hour: "numeric", minute: "2-digit" });
  return `${datePart} · ${timePart}`;
}

export function formatRelativeTime(iso: string | null): string {
  if (!iso) return "Never";
  const dt = new Date(iso);
  if (Number.isNaN(dt.getTime())) return "Unknown";
  const sec = Math.max(0, Math.round((Date.now() - dt.getTime()) / 1000));
  if (sec < 10) return "Just now";
  if (sec < 60) return `${sec}s ago`;
  const min = Math.round(sec / 60);
  if (min < 60) return `${min}m ago`;
  const hr = Math.round(min / 60);
  if (hr < 24) return `${hr}h ago`;
  return dt.toLocaleDateString([], { month: "short", day: "numeric" });
}
