import {
  ArrowLeft,
  CheckCircle2,
  Pause,
  Play,
  Plus,
  Trash2,
  X,
} from "lucide-react";
import { useCallback, useEffect, useState } from "react";

import type { FocusApiClient } from "../lib/api";
import type {
  LearningGoalDetail,
  LearningGoalSummary,
  LearningTopicNode,
  TopicStatus,
} from "../types";

interface LearningPanelProps {
  client: FocusApiClient;
  onClose: () => void;
  onChanged: () => void;
}

const NEXT_STATUS: Record<TopicStatus, TopicStatus> = {
  not_started: "in_progress",
  in_progress: "completed",
  completed: "not_started",
};

const STATUS_LABEL: Record<TopicStatus, string> = {
  not_started: "Todo",
  in_progress: "Active",
  completed: "Done",
};

function flattenTopics(nodes: LearningTopicNode[], out: LearningTopicNode[] = []): LearningTopicNode[] {
  for (const n of nodes) {
    out.push(n);
    if (n.children.length) flattenTopics(n.children, out);
  }
  return out;
}

export function LearningPanel({ client, onClose, onChanged }: LearningPanelProps) {
  const [goals, setGoals] = useState<LearningGoalSummary[]>([]);
  const [selectedGoal, setSelectedGoal] = useState<LearningGoalDetail | null>(null);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const [newGoalName, setNewGoalName] = useState("");
  const [newTopicTitle, setNewTopicTitle] = useState("");
  const [newTopicParent, setNewTopicParent] = useState("");
  const [newTopicPrereq, setNewTopicPrereq] = useState("");

  const loadGoals = useCallback(async () => {
    setLoading(true);
    try {
      setGoals(await client.listLearningGoals());
      setError(null);
    } catch {
      setError("Failed to load learning goals.");
    } finally {
      setLoading(false);
    }
  }, [client]);

  const loadGoalDetail = useCallback(
    async (goalId: string) => {
      setBusy(true);
      try {
        setSelectedGoal(await client.getLearningGoal(goalId));
        setError(null);
      } catch {
        setError("Failed to load roadmap.");
      } finally {
        setBusy(false);
      }
    },
    [client]
  );

  useEffect(() => {
    void loadGoals();
  }, [loadGoals]);

  async function handleAddGoal(e: React.FormEvent) {
    e.preventDefault();
    if (!newGoalName.trim()) return;
    setBusy(true);
    try {
      const created = await client.createLearningGoal({ name: newGoalName.trim() });
      setNewGoalName("");
      await loadGoals();
      setSelectedGoal(created);
      onChanged();
    } catch {
      setError("Could not create learning goal.");
    } finally {
      setBusy(false);
    }
  }

  async function handleToggleGoalActive(goal: LearningGoalSummary) {
    setBusy(true);
    try {
      const updated = await client.updateLearningGoal(goal.id, { is_active: !goal.is_active });
      await loadGoals();
      if (selectedGoal?.id === goal.id) setSelectedGoal(updated);
      onChanged();
    } catch {
      setError("Could not update goal.");
    } finally {
      setBusy(false);
    }
  }

  async function handleDeleteGoal(goalId: string) {
    setBusy(true);
    try {
      await client.deleteLearningGoal(goalId);
      if (selectedGoal?.id === goalId) setSelectedGoal(null);
      await loadGoals();
      onChanged();
    } catch {
      setError("Could not delete goal.");
    } finally {
      setBusy(false);
    }
  }

  async function handleAddTopic(e: React.FormEvent) {
    e.preventDefault();
    if (!selectedGoal || !newTopicTitle.trim()) return;
    setBusy(true);
    try {
      await client.createLearningTopic(selectedGoal.id, {
        title: newTopicTitle.trim(),
        parent_topic_id: newTopicParent || null,
        prerequisite_ids: newTopicPrereq ? [newTopicPrereq] : [],
      });
      setNewTopicTitle("");
      setNewTopicPrereq("");
      await loadGoalDetail(selectedGoal.id);
      await loadGoals();
      onChanged();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not add topic.");
    } finally {
      setBusy(false);
    }
  }

  async function handleCycleStatus(topic: LearningTopicNode) {
    if (!selectedGoal) return;
    setBusy(true);
    try {
      await client.updateLearningTopic(topic.id, { status: NEXT_STATUS[topic.status] });
      await loadGoalDetail(selectedGoal.id);
      await loadGoals();
      onChanged();
    } catch {
      setError("Could not update topic status.");
    } finally {
      setBusy(false);
    }
  }

  async function handleLogStudy(topic: LearningTopicNode | null) {
    if (!selectedGoal) return;
    setBusy(true);
    try {
      await client.logLearningSession(selectedGoal.id, { topic_id: topic?.id ?? null });
      await loadGoalDetail(selectedGoal.id);
      await loadGoals();
      onChanged();
    } catch {
      setError("Could not log study session.");
    } finally {
      setBusy(false);
    }
  }

  async function handleDeleteTopic(topicId: string) {
    if (!selectedGoal) return;
    setBusy(true);
    try {
      await client.deleteLearningTopic(topicId);
      await loadGoalDetail(selectedGoal.id);
      await loadGoals();
      onChanged();
    } catch {
      setError("Could not delete topic.");
    } finally {
      setBusy(false);
    }
  }

  const allTopicsFlat = selectedGoal ? flattenTopics(selectedGoal.topics) : [];

  function renderTopicNode(node: LearningTopicNode, depth: number) {
    return (
      <div key={node.id} style={{ marginLeft: depth * 12 }}>
        <div className="topic-row">
          <button
            type="button"
            className={`topic-status-chip ${node.status}`}
            disabled={busy}
            title="Click to cycle status (Todo → Active → Done)"
            onClick={() => void handleCycleStatus(node)}
          >
            {STATUS_LABEL[node.status]}
          </button>
          <div className="topic-title-wrap">
            <span className={node.status === "completed" ? "topic-done" : ""}>{node.title}</span>
            {!node.prerequisites_met && node.status !== "completed" && (
              <span className="topic-prereq-warn">prereq pending</span>
            )}
          </div>
          <div className="manage-item-actions">
            <button
              type="button"
              className="focus-btn log"
              disabled={busy}
              title="Log study session on this topic"
              onClick={() => void handleLogStudy(node)}
            >
              <CheckCircle2 size={10} />
              Log
            </button>
            <button
              type="button"
              className="icon-btn"
              disabled={busy}
              title="Delete topic"
              onClick={() => void handleDeleteTopic(node.id)}
            >
              <Trash2 size={11} />
            </button>
          </div>
        </div>
        {node.children.map((child) => renderTopicNode(child, depth + 1))}
      </div>
    );
  }

  return (
    <div className="overlay-backdrop" onClick={onClose}>
      <div className="overlay-panel" onClick={(e) => e.stopPropagation()}>
        <div className="overlay-head">
          <div style={{ display: "flex", alignItems: "center", gap: 6 }}>
            {selectedGoal && (
              <button
                type="button"
                className="icon-btn"
                onClick={() => setSelectedGoal(null)}
                title="Back to learning goals"
              >
                <ArrowLeft size={13} />
              </button>
            )}
            <span>{selectedGoal ? selectedGoal.name : "Learning Roadmaps"}</span>
          </div>
          <button type="button" className="icon-btn" onClick={onClose}>
            <X size={14} />
          </button>
        </div>

        <div className="overlay-body">
          {error && <div className="banner danger">{error}</div>}

          {!selectedGoal ? (
            <>
              <form className="manage-add-form" onSubmit={(e) => void handleAddGoal(e)}>
                <div className="capture-row">
                  <input
                    type="text"
                    className="capture-input"
                    placeholder="New learning goal (e.g. Compiler Design)"
                    value={newGoalName}
                    onChange={(e) => setNewGoalName(e.target.value)}
                  />
                  <button
                    type="submit"
                    className="primary-btn"
                    style={{ height: 30 }}
                    disabled={!newGoalName.trim() || busy}
                  >
                    <Plus size={12} />
                  </button>
                </div>
              </form>

              {loading ? (
                <div className="empty-note">Loading learning goals…</div>
              ) : goals.length === 0 ? (
                <div className="empty-note">No learning goals yet. Add one above.</div>
              ) : (
                <div className="manage-list">
                  {goals.map((g) => (
                    <div className={`manage-item${!g.is_active ? " paused" : ""}`} key={g.id}>
                      <button
                        type="button"
                        className="manage-item-main as-btn"
                        onClick={() => void loadGoalDetail(g.id)}
                      >
                        <div className="manage-item-title">{g.name}</div>
                        <div className="manage-item-meta">
                          <span>
                            {g.completed_topics}/{g.total_topics} topics ({g.percent_complete}%)
                          </span>
                          {g.next_eligible_topic_title && (
                            <span>Next: {g.next_eligible_topic_title}</span>
                          )}
                        </div>
                      </button>
                      <div className="manage-item-actions">
                        <button
                          type="button"
                          className="icon-btn"
                          title={g.is_active ? "Pause goal" : "Resume goal"}
                          disabled={busy}
                          onClick={() => void handleToggleGoalActive(g)}
                        >
                          {g.is_active ? <Pause size={12} /> : <Play size={12} />}
                        </button>
                        <button
                          type="button"
                          className="icon-btn"
                          title="Delete goal"
                          disabled={busy}
                          onClick={() => void handleDeleteGoal(g.id)}
                        >
                          <Trash2 size={12} />
                        </button>
                      </div>
                    </div>
                  ))}
                </div>
              )}
            </>
          ) : (
            <>
              <form className="manage-add-form" onSubmit={(e) => void handleAddTopic(e)}>
                <input
                  type="text"
                  className="capture-input"
                  placeholder="Add topic or subtopic"
                  value={newTopicTitle}
                  onChange={(e) => setNewTopicTitle(e.target.value)}
                />
                <div className="manage-form-row">
                  <select
                    className="mini-select"
                    value={newTopicParent}
                    onChange={(e) => setNewTopicParent(e.target.value)}
                    title="Optional parent topic"
                  >
                    <option value="">Top-level topic</option>
                    {allTopicsFlat.map((t) => (
                      <option key={t.id} value={t.id}>
                        Under: {t.title}
                      </option>
                    ))}
                  </select>
                  <select
                    className="mini-select"
                    value={newTopicPrereq}
                    onChange={(e) => setNewTopicPrereq(e.target.value)}
                    title="Optional prerequisite"
                  >
                    <option value="">No prereq</option>
                    {allTopicsFlat.map((t) => (
                      <option key={t.id} value={t.id}>
                        Prereq: {t.title}
                      </option>
                    ))}
                  </select>
                  <button
                    type="submit"
                    className="primary-btn"
                    style={{ height: 24, fontSize: 11 }}
                    disabled={!newTopicTitle.trim() || busy}
                  >
                    <Plus size={12} />
                    Add
                  </button>
                </div>
              </form>

              <div className="manage-list">
                {selectedGoal.topics.length === 0 ? (
                  <div className="empty-note">Add ordered topics to build your manual roadmap.</div>
                ) : (
                  selectedGoal.topics.map((node) => renderTopicNode(node, 0))
                )}
              </div>
            </>
          )}
        </div>
      </div>
    </div>
  );
}
