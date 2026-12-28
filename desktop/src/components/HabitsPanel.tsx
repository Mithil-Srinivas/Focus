import { CheckCircle2, Pause, Play, Plus, Trash2, X } from "lucide-react";
import { useCallback, useEffect, useState } from "react";

import type { FocusApiClient } from "../lib/api";
import type { Habit } from "../types";

interface HabitsPanelProps {
  client: FocusApiClient;
  onClose: () => void;
  onChanged: () => void;
}

const PACE_LABELS: Record<Habit["stats"]["pace_status"], string> = {
  completed_week: "Goal met",
  due_today: "Due today",
  behind: "Behind pace",
  on_track: "On track",
  paused: "Paused",
};

export function HabitsPanel({ client, onClose, onChanged }: HabitsPanelProps) {
  const [habits, setHabits] = useState<Habit[]>([]);
  const [loading, setLoading] = useState(true);
  const [busyId, setBusyId] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const [name, setName] = useState("");
  const [weeklyTarget, setWeeklyTarget] = useState(2);
  const [duration, setDuration] = useState("");

  const load = useCallback(async () => {
    setLoading(true);
    try {
      setHabits(await client.listHabits());
      setError(null);
    } catch {
      setError("Failed to load habits.");
    } finally {
      setLoading(false);
    }
  }, [client]);

  useEffect(() => {
    void load();
  }, [load]);

  async function handleAdd(e: React.FormEvent) {
    e.preventDefault();
    if (!name.trim()) return;
    setBusyId("create");
    try {
      await client.createHabit({
        name: name.trim(),
        weekly_target: weeklyTarget,
        estimated_duration_minutes: duration ? Number(duration) : null,
      });
      setName("");
      setDuration("");
      await load();
      onChanged();
    } catch {
      setError("Could not create habit.");
    } finally {
      setBusyId(null);
    }
  }

  async function handleLog(habit: Habit) {
    setBusyId(habit.id);
    try {
      await client.logHabitSession(habit.id, {
        duration_minutes: habit.estimated_duration_minutes,
      });
      await load();
      onChanged();
    } catch {
      setError("Could not log session.");
    } finally {
      setBusyId(null);
    }
  }

  async function handleToggleActive(habit: Habit) {
    setBusyId(habit.id);
    try {
      await client.updateHabit(habit.id, { is_active: !habit.is_active });
      await load();
      onChanged();
    } catch {
      setError("Could not update habit.");
    } finally {
      setBusyId(null);
    }
  }

  async function handleDelete(habit: Habit) {
    setBusyId(habit.id);
    try {
      await client.deleteHabit(habit.id);
      await load();
      onChanged();
    } catch {
      setError("Could not delete habit.");
    } finally {
      setBusyId(null);
    }
  }

  return (
    <div className="overlay-backdrop" onClick={onClose}>
      <div className="overlay-panel" onClick={(e) => e.stopPropagation()}>
        <div className="overlay-head">
          <span>Habits (Weekly Targets)</span>
          <button type="button" className="icon-btn" onClick={onClose}>
            <X size={14} />
          </button>
        </div>

        <div className="overlay-body">
          {error && <div className="banner danger">{error}</div>}

          <form className="manage-add-form" onSubmit={(e) => void handleAdd(e)}>
            <input
              type="text"
              className="capture-input"
              placeholder="New habit (e.g. Guitar, Art, Reading)"
              value={name}
              onChange={(e) => setName(e.target.value)}
            />
            <div className="manage-form-row">
              <label className="manage-inline-label">
                <span>/week</span>
                <input
                  type="number"
                  min={1}
                  max={14}
                  className="mini-input"
                  style={{ width: 52 }}
                  value={weeklyTarget}
                  onChange={(e) => setWeeklyTarget(Math.max(1, Math.min(14, Number(e.target.value) || 1)))}
                />
              </label>
              <label className="manage-inline-label">
                <span>min</span>
                <input
                  type="number"
                  min={1}
                  max={600}
                  placeholder="opt"
                  className="mini-input"
                  style={{ width: 58 }}
                  value={duration}
                  onChange={(e) => setDuration(e.target.value)}
                />
              </label>
              <button
                type="submit"
                className="primary-btn"
                style={{ height: 26, fontSize: 11 }}
                disabled={!name.trim() || busyId === "create"}
              >
                <Plus size={12} />
                Add
              </button>
            </div>
          </form>

          {loading ? (
            <div className="empty-note">Loading habits…</div>
          ) : habits.length === 0 ? (
            <div className="empty-note">No habits yet. Add recurring activities above.</div>
          ) : (
            <div className="manage-list">
              {habits.map((h) => (
                <div className={`manage-item${!h.is_active ? " paused" : ""}`} key={h.id}>
                  <div className="manage-item-main">
                    <div className="manage-item-title">{h.name}</div>
                    <div className="manage-item-meta">
                      <span>
                        {h.stats.completed_this_week}/{h.weekly_target} this week
                      </span>
                      <span className={`pace-badge ${h.stats.pace_status}`}>
                        {PACE_LABELS[h.stats.pace_status]}
                      </span>
                      {h.estimated_duration_minutes && <span>{h.estimated_duration_minutes}m</span>}
                    </div>
                  </div>
                  <div className="manage-item-actions">
                    <button
                      type="button"
                      className="focus-btn log"
                      disabled={busyId === h.id}
                      title="Log completed session today"
                      onClick={() => void handleLog(h)}
                    >
                      <CheckCircle2 size={11} />
                      Log
                    </button>
                    <button
                      type="button"
                      className="icon-btn"
                      title={h.is_active ? "Pause habit" : "Resume habit"}
                      disabled={busyId === h.id}
                      onClick={() => void handleToggleActive(h)}
                    >
                      {h.is_active ? <Pause size={12} /> : <Play size={12} />}
                    </button>
                    <button
                      type="button"
                      className="icon-btn"
                      title="Delete habit"
                      disabled={busyId === h.id}
                      onClick={() => void handleDelete(h)}
                    >
                      <Trash2 size={12} />
                    </button>
                  </div>
                </div>
              ))}
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
