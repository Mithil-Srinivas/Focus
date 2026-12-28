"""Business logic for the dedicated Learning system: manual roadmaps, prerequisites, sessions, and selection."""

from dataclasses import dataclass
from datetime import date
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import (
    LearningGoalModel,
    LearningSessionModel,
    LearningTopicModel,
    utcnow,
)
from app.errors import AppError, NotFoundError
from app.schemas.learning import (
    LearningGoalCreateRequest,
    LearningGoalDetailResponse,
    LearningGoalSummaryResponse,
    LearningGoalUpdateRequest,
    LearningSessionCreateRequest,
    LearningSessionResponse,
    LearningTopicCreateRequest,
    LearningTopicNodeResponse,
    LearningTopicUpdateRequest,
    TopicReorderRequest,
)


def _validation_error(message: str) -> AppError:
    return AppError(code="validation_error", message=message, status_code=422)


def _days_between(date_str: str | None, reference_date: date) -> int | None:
    if not date_str:
        return None
    try:
        d = date.fromisoformat(date_str[:10])
    except ValueError:
        return None
    return max(0, (reference_date - d).days)


def _prerequisites_met(topic: LearningTopicModel, topics_by_id: dict[str, LearningTopicModel]) -> bool:
    for pid in topic.prerequisite_ids or []:
        prereq = topics_by_id.get(pid)
        if prereq is None or prereq.status != "completed":
            return False
    return True


def _detect_prereq_cycle(
    topics_by_id: dict[str, LearningTopicModel],
    candidate_id: str,
    candidate_prereqs: list[str],
) -> bool:
    """Return True if adding candidate_prereqs to candidate_id creates a prerequisite cycle."""
    # Graph edge: topic -> its prerequisites. Check if candidate_id is reachable from candidate_prereqs.
    visited: set[str] = set()
    stack = list(candidate_prereqs)
    while stack:
        current = stack.pop()
        if current == candidate_id:
            return True
        if current in visited:
            continue
        visited.add(current)
        node = topics_by_id.get(current)
        if node is not None:
            stack.extend(node.prerequisite_ids or [])
    return False


def _detect_parent_cycle(
    topics_by_id: dict[str, LearningTopicModel],
    topic_id: str,
    new_parent_id: str | None,
) -> bool:
    cur = new_parent_id
    visited: set[str] = set()
    while cur is not None:
        if cur == topic_id:
            return True
        if cur in visited:
            return True
        visited.add(cur)
        parent = topics_by_id.get(cur)
        cur = parent.parent_topic_id if parent is not None else None
    return False


def _build_children_map(topics: list[LearningTopicModel]) -> dict[str | None, list[LearningTopicModel]]:
    children_map: dict[str | None, list[LearningTopicModel]] = {}
    valid_ids = {t.id for t in topics}
    for t in topics:
        pid = t.parent_topic_id if (t.parent_topic_id in valid_ids) else None
        children_map.setdefault(pid, []).append(t)
    for group in children_map.values():
        group.sort(key=lambda t: (t.sort_order, t.created_at, t.title.lower()))
    return children_map


def _preorder_topics(children_map: dict[str | None, list[LearningTopicModel]]) -> list[LearningTopicModel]:
    ordered: list[LearningTopicModel] = []

    def visit(parent_id: str | None) -> None:
        for child in children_map.get(parent_id, []):
            ordered.append(child)
            visit(child.id)

    visit(None)
    return ordered


def _build_topic_tree(
    topics: list[LearningTopicModel],
) -> tuple[list[LearningTopicNodeResponse], dict[str, LearningTopicModel]]:
    topics_by_id = {t.id: t for t in topics}
    children_map = _build_children_map(topics)

    def build_node(t: LearningTopicModel) -> LearningTopicNodeResponse:
        child_models = children_map.get(t.id, [])
        return LearningTopicNodeResponse(
            id=t.id,
            goal_id=t.goal_id,
            parent_topic_id=t.parent_topic_id,
            title=t.title,
            description=t.description,
            status=t.status,  # type: ignore[arg-type]
            sort_order=t.sort_order,
            prerequisite_ids=list(t.prerequisite_ids or []),
            prerequisites_met=_prerequisites_met(t, topics_by_id),
            is_leaf=len(child_models) == 0,
            notes=t.notes,
            children=[build_node(c) for c in child_models],
            created_at=t.created_at,
            updated_at=t.updated_at,
        )

    roots = [build_node(t) for t in children_map.get(None, [])]
    return roots, topics_by_id


def _eligible_leaf_topics(topics: list[LearningTopicModel]) -> list[LearningTopicModel]:
    """Return ordered eligible non-completed topics, preferring specific leaf subtopics over broad parents."""
    topics_by_id = {t.id: t for t in topics}
    children_map = _build_children_map(topics)
    ordered = _preorder_topics(children_map)

    eligible: list[LearningTopicModel] = []
    for t in ordered:
        if t.status == "completed":
            continue
        if not _prerequisites_met(t, topics_by_id):
            continue
        # If this topic has any non-completed children, prefer recommending those specific subtopics first.
        non_completed_children = [
            c for c in children_map.get(t.id, []) if c.status != "completed"
        ]
        if non_completed_children:
            continue
        eligible.append(t)
    return eligible


def _build_goal_summary(
    goal: LearningGoalModel,
    topics: list[LearningTopicModel],
    sessions: list[LearningSessionModel],
    reference_date: date,
) -> LearningGoalSummaryResponse:
    topics_by_id = {t.id: t for t in topics}
    total_topics = len(topics)
    completed_topics = sum(1 for t in topics if t.status == "completed")
    in_progress_topics = sum(1 for t in topics if t.status == "in_progress")
    percent_complete = int(round((completed_topics / total_topics) * 100)) if total_topics > 0 else 0

    sessions_sorted = sorted(
        sessions,
        key=lambda s: (s.session_date, s.occurred_at),
        reverse=True,
    )
    last_session = sessions_sorted[0] if sessions_sorted else None
    last_topic = (
        topics_by_id.get(last_session.topic_id)
        if last_session and last_session.topic_id
        else None
    )

    eligible = _eligible_leaf_topics(topics)
    in_prog_eligible = [t for t in eligible if t.status == "in_progress"]
    next_topic = in_prog_eligible[0] if in_prog_eligible else (eligible[0] if eligible else None)

    return LearningGoalSummaryResponse(
        id=goal.id,
        name=goal.name,
        description=goal.description,
        is_active=goal.is_active,
        notes=goal.notes,
        sort_order=goal.sort_order,
        total_topics=total_topics,
        completed_topics=completed_topics,
        in_progress_topics=in_progress_topics,
        percent_complete=percent_complete,
        last_session_date=last_session.session_date if last_session else None,
        days_since_last_session=_days_between(
            last_session.session_date if last_session else None, reference_date
        ),
        last_topic_id=last_topic.id if last_topic else None,
        last_topic_title=last_topic.title if last_topic else None,
        next_eligible_topic_id=next_topic.id if next_topic else None,
        next_eligible_topic_title=next_topic.title if next_topic else None,
        created_at=goal.created_at,
        updated_at=goal.updated_at,
    )


def list_learning_goals(
    session: Session,
    reference_date: date,
    *,
    active_only: bool = False,
) -> list[LearningGoalSummaryResponse]:
    stmt = select(LearningGoalModel).order_by(
        LearningGoalModel.is_active.desc(),
        LearningGoalModel.sort_order.asc(),
        LearningGoalModel.name.asc(),
    )
    if active_only:
        stmt = stmt.where(LearningGoalModel.is_active.is_(True))
    goals = list(session.scalars(stmt).all())
    if not goals:
        return []

    goal_ids = [g.id for g in goals]
    all_topics = list(
        session.scalars(
            select(LearningTopicModel).where(LearningTopicModel.goal_id.in_(goal_ids))
        ).all()
    )
    all_sessions = list(
        session.scalars(
            select(LearningSessionModel).where(LearningSessionModel.goal_id.in_(goal_ids))
        ).all()
    )
    topics_by_goal: dict[str, list[LearningTopicModel]] = {g.id: [] for g in goals}
    sessions_by_goal: dict[str, list[LearningSessionModel]] = {g.id: [] for g in goals}
    for t in all_topics:
        topics_by_goal[t.goal_id].append(t)
    for s in all_sessions:
        sessions_by_goal[s.goal_id].append(s)

    return [
        _build_goal_summary(g, topics_by_goal[g.id], sessions_by_goal[g.id], reference_date)
        for g in goals
    ]


def get_learning_goal_detail(
    session: Session,
    goal_id: str,
    reference_date: date,
) -> LearningGoalDetailResponse:
    goal = session.get(LearningGoalModel, goal_id)
    if goal is None:
        raise NotFoundError("Learning goal not found.")
    topics = list(
        session.scalars(
            select(LearningTopicModel).where(LearningTopicModel.goal_id == goal_id)
        ).all()
    )
    sessions = list(
        session.scalars(
            select(LearningSessionModel).where(LearningSessionModel.goal_id == goal_id)
        ).all()
    )
    summary = _build_goal_summary(goal, topics, sessions, reference_date)
    tree, _ = _build_topic_tree(topics)
    return LearningGoalDetailResponse(**summary.model_dump(), topics=tree)


def create_learning_goal(
    session: Session,
    payload: LearningGoalCreateRequest,
    reference_date: date,
) -> LearningGoalDetailResponse:
    goal = LearningGoalModel(
        name=payload.name.strip(),
        description=payload.description.strip() if payload.description else None,
        is_active=payload.is_active,
        notes=payload.notes.strip() if payload.notes else None,
        sort_order=payload.sort_order,
    )
    session.add(goal)
    session.commit()
    session.refresh(goal)
    return get_learning_goal_detail(session, goal.id, reference_date)


def update_learning_goal(
    session: Session,
    goal_id: str,
    payload: LearningGoalUpdateRequest,
    reference_date: date,
) -> LearningGoalDetailResponse:
    goal = session.get(LearningGoalModel, goal_id)
    if goal is None:
        raise NotFoundError("Learning goal not found.")

    fields_set = payload.model_fields_set
    if "name" in fields_set and payload.name is not None:
        goal.name = payload.name.strip()
    if "description" in fields_set:
        goal.description = payload.description.strip() if payload.description else None
    if "is_active" in fields_set and payload.is_active is not None:
        goal.is_active = payload.is_active
    if "notes" in fields_set:
        goal.notes = payload.notes.strip() if payload.notes else None
    if "sort_order" in fields_set and payload.sort_order is not None:
        goal.sort_order = payload.sort_order

    session.commit()
    return get_learning_goal_detail(session, goal.id, reference_date)


def delete_learning_goal(session: Session, goal_id: str) -> None:
    goal = session.get(LearningGoalModel, goal_id)
    if goal is None:
        raise NotFoundError("Learning goal not found.")
    session.delete(goal)
    session.commit()


def create_learning_topic(
    session: Session,
    goal_id: str,
    payload: LearningTopicCreateRequest,
    reference_date: date,
) -> LearningTopicNodeResponse:
    goal = session.get(LearningGoalModel, goal_id)
    if goal is None:
        raise NotFoundError("Learning goal not found.")

    existing = list(
        session.scalars(
            select(LearningTopicModel).where(LearningTopicModel.goal_id == goal_id)
        ).all()
    )
    topics_by_id = {t.id: t for t in existing}

    parent_id = (payload.parent_topic_id or "").strip() or None
    if parent_id is not None and parent_id not in topics_by_id:
        raise _validation_error("Parent topic does not exist in this learning goal.")

    dedup_prereqs = list(dict.fromkeys(pid.strip() for pid in payload.prerequisite_ids if pid.strip()))
    for pid in dedup_prereqs:
        if pid not in topics_by_id:
            raise _validation_error(f"Prerequisite topic '{pid}' does not exist in this learning goal.")

    siblings = [t for t in existing if t.parent_topic_id == parent_id]
    sort_order = (
        payload.sort_order
        if payload.sort_order is not None
        else (max((s.sort_order for s in siblings), default=-1) + 1)
    )

    topic = LearningTopicModel(
        goal_id=goal_id,
        parent_topic_id=parent_id,
        title=payload.title.strip(),
        description=payload.description.strip() if payload.description else None,
        status=payload.status,
        sort_order=sort_order,
        prerequisite_ids=dedup_prereqs,
        notes=payload.notes.strip() if payload.notes else None,
    )
    session.add(topic)
    session.commit()
    session.refresh(topic)

    detail = get_learning_goal_detail(session, goal_id, reference_date)
    found = _find_node(detail.topics, topic.id)
    assert found is not None
    return found


def _find_node(nodes: list[LearningTopicNodeResponse], topic_id: str) -> LearningTopicNodeResponse | None:
    for n in nodes:
        if n.id == topic_id:
            return n
        child_hit = _find_node(n.children, topic_id)
        if child_hit is not None:
            return child_hit
    return None


def update_learning_topic(
    session: Session,
    topic_id: str,
    payload: LearningTopicUpdateRequest,
    reference_date: date,
) -> LearningTopicNodeResponse:
    topic = session.get(LearningTopicModel, topic_id)
    if topic is None:
        raise NotFoundError("Learning topic not found.")

    siblings = list(
        session.scalars(
            select(LearningTopicModel).where(LearningTopicModel.goal_id == topic.goal_id)
        ).all()
    )
    topics_by_id = {t.id: t for t in siblings}
    fields_set = payload.model_fields_set

    if "parent_topic_id" in fields_set:
        new_parent = (payload.parent_topic_id or "").strip() or None
        if new_parent is not None:
            if new_parent == topic.id:
                raise _validation_error("A topic cannot be its own parent.")
            if new_parent not in topics_by_id:
                raise _validation_error("Parent topic does not exist in this learning goal.")
            if _detect_parent_cycle(topics_by_id, topic.id, new_parent):
                raise _validation_error("Parent change would create a cycle in the topic tree.")
        topic.parent_topic_id = new_parent

    if "prerequisite_ids" in fields_set and payload.prerequisite_ids is not None:
        dedup_prereqs = list(
            dict.fromkeys(pid.strip() for pid in payload.prerequisite_ids if pid.strip())
        )
        for pid in dedup_prereqs:
            if pid == topic.id:
                raise _validation_error("A topic cannot be a prerequisite of itself.")
            if pid not in topics_by_id:
                raise _validation_error(f"Prerequisite topic '{pid}' does not exist in this learning goal.")
        if _detect_prereq_cycle(topics_by_id, topic.id, dedup_prereqs):
            raise _validation_error("Prerequisite selection would create a dependency cycle.")
        topic.prerequisite_ids = dedup_prereqs

    if "title" in fields_set and payload.title is not None:
        topic.title = payload.title.strip()
    if "description" in fields_set:
        topic.description = payload.description.strip() if payload.description else None
    if "status" in fields_set and payload.status is not None:
        topic.status = payload.status
    if "sort_order" in fields_set and payload.sort_order is not None:
        topic.sort_order = payload.sort_order
    if "notes" in fields_set:
        topic.notes = payload.notes.strip() if payload.notes else None

    session.commit()
    detail = get_learning_goal_detail(session, topic.goal_id, reference_date)
    found = _find_node(detail.topics, topic.id)
    assert found is not None
    return found


def reorder_learning_topics(
    session: Session,
    goal_id: str,
    payload: TopicReorderRequest,
    reference_date: date,
) -> LearningGoalDetailResponse:
    goal = session.get(LearningGoalModel, goal_id)
    if goal is None:
        raise NotFoundError("Learning goal not found.")

    topics = list(
        session.scalars(
            select(LearningTopicModel).where(LearningTopicModel.goal_id == goal_id)
        ).all()
    )
    topics_by_id = {t.id: t for t in topics}

    # Apply parent updates first only after validating against cycles.
    for item in payload.items:
        topic = topics_by_id.get(item.topic_id)
        if topic is None:
            raise _validation_error(f"Topic '{item.topic_id}' does not belong to this learning goal.")
        if item.parent_topic_id is not None:
            new_parent = item.parent_topic_id.strip() or None
            if new_parent is not None and new_parent not in topics_by_id:
                raise _validation_error("Parent topic does not exist in this learning goal.")
            if _detect_parent_cycle(topics_by_id, topic.id, new_parent):
                raise _validation_error("Reorder would create a cycle in the topic tree.")
            topic.parent_topic_id = new_parent
        topic.sort_order = item.sort_order

    session.commit()
    return get_learning_goal_detail(session, goal_id, reference_date)


def delete_learning_topic(session: Session, topic_id: str) -> None:
    topic = session.get(LearningTopicModel, topic_id)
    if topic is None:
        raise NotFoundError("Learning topic not found.")

    # Clean up references to the deleted topic inside sibling prerequisite_ids lists.
    siblings = list(
        session.scalars(
            select(LearningTopicModel).where(
                LearningTopicModel.goal_id == topic.goal_id,
                LearningTopicModel.id != topic.id,
            )
        ).all()
    )
    for sib in siblings:
        if sib.prerequisite_ids and topic.id in sib.prerequisite_ids:
            sib.prerequisite_ids = [pid for pid in sib.prerequisite_ids if pid != topic.id]

    session.delete(topic)
    session.commit()


def list_learning_sessions(
    session: Session,
    goal_id: str,
    *,
    limit: int = 50,
) -> list[LearningSessionResponse]:
    goal = session.get(LearningGoalModel, goal_id)
    if goal is None:
        raise NotFoundError("Learning goal not found.")

    rows = list(
        session.scalars(
            select(LearningSessionModel)
            .where(LearningSessionModel.goal_id == goal_id)
            .order_by(LearningSessionModel.session_date.desc(), LearningSessionModel.occurred_at.desc())
            .limit(limit)
        ).all()
    )
    topic_ids = {r.topic_id for r in rows if r.topic_id}
    topics_map = (
        {
            t.id: t.title
            for t in session.scalars(
                select(LearningTopicModel).where(LearningTopicModel.id.in_(topic_ids))
            ).all()
        }
        if topic_ids
        else {}
    )
    return [
        LearningSessionResponse(
            id=r.id,
            goal_id=r.goal_id,
            topic_id=r.topic_id,
            topic_title=topics_map.get(r.topic_id) if r.topic_id else None,
            session_date=r.session_date,
            occurred_at=r.occurred_at,
            duration_minutes=r.duration_minutes,
            notes=r.notes,
            created_at=r.created_at,
        )
        for r in rows
    ]


def log_learning_session(
    session: Session,
    goal_id: str,
    payload: LearningSessionCreateRequest,
    tz: ZoneInfo,
) -> LearningSessionResponse:
    goal = session.get(LearningGoalModel, goal_id)
    if goal is None:
        raise NotFoundError("Learning goal not found.")

    topic_title: str | None = None
    topic_id = (payload.topic_id or "").strip() or None
    if topic_id is not None:
        topic = session.get(LearningTopicModel, topic_id)
        if topic is None or topic.goal_id != goal_id:
            raise _validation_error("Topic does not exist in this learning goal.")
        topic_title = topic.title

    now = utcnow()
    session_date = payload.session_date or now.astimezone(tz).date().isoformat()
    # Explicitly note: logging a session records study activity; it never silently marks a topic completed.
    row = LearningSessionModel(
        goal_id=goal_id,
        topic_id=topic_id,
        session_date=session_date,
        occurred_at=now,
        duration_minutes=payload.duration_minutes,
        notes=payload.notes.strip() if payload.notes else None,
    )
    session.add(row)
    session.commit()
    session.refresh(row)
    return LearningSessionResponse(
        id=row.id,
        goal_id=row.goal_id,
        topic_id=row.topic_id,
        topic_title=topic_title,
        session_date=row.session_date,
        occurred_at=row.occurred_at,
        duration_minutes=row.duration_minutes,
        notes=row.notes,
        created_at=row.created_at,
    )


def delete_learning_session(session: Session, session_id: str) -> None:
    row = session.get(LearningSessionModel, session_id)
    if row is None:
        raise NotFoundError("Learning session not found.")
    session.delete(row)
    session.commit()


# ---------------------------------------------------------------------------
# Independent Learning Candidate Selection (never mixed with Habits or Tasks)
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class LearningCandidate:
    goal_id: str
    goal_name: str
    topic_id: str
    topic_title: str
    parent_title: str | None
    topic_status: str  # "in_progress" | "not_started"
    selection_reason: str  # "continue_last_session" | "continue_in_progress" | "next_in_roadmap" | "neglected_goal"
    last_session_date: str | None
    days_since_last_session: int | None
    is_last_studied_goal: bool


def select_learning_candidates(
    session: Session,
    reference_date: date,
    recently_dismissed_keys: set[str] | None = None,
) -> list[LearningCandidate]:
    """Select eligible learning topics respecting roadmap order, prerequisites, and continuity.

    Priority:
    1. Continuing an unfinished (`in_progress`) topic from the most recent study session.
    2. Other `in_progress` eligible topics (most recently studied first).
    3. Next eligible `not_started` leaf topic in manual sort order within the most recently studied goal.
    4. Neglected active learning goal (longest since last session) for gentle variety.
    """
    dismissed = recently_dismissed_keys or set()
    active_goals = list(
        session.scalars(
            select(LearningGoalModel)
            .where(LearningGoalModel.is_active.is_(True))
            .order_by(LearningGoalModel.sort_order.asc(), LearningGoalModel.name.asc())
        ).all()
    )
    if not active_goals:
        return []

    goal_ids = [g.id for g in active_goals]
    all_topics = list(
        session.scalars(
            select(LearningTopicModel).where(LearningTopicModel.goal_id.in_(goal_ids))
        ).all()
    )
    all_sessions = list(
        session.scalars(
            select(LearningSessionModel)
            .where(LearningSessionModel.goal_id.in_(goal_ids))
            .order_by(LearningSessionModel.session_date.desc(), LearningSessionModel.occurred_at.desc())
        ).all()
    )

    topics_by_goal: dict[str, list[LearningTopicModel]] = {g.id: [] for g in active_goals}
    topics_by_id: dict[str, LearningTopicModel] = {}
    for t in all_topics:
        topics_by_goal[t.goal_id].append(t)
        topics_by_id[t.id] = t

    sessions_by_goal: dict[str, list[LearningSessionModel]] = {g.id: [] for g in active_goals}
    for s in all_sessions:
        sessions_by_goal[s.goal_id].append(s)

    most_recent_session = all_sessions[0] if all_sessions else None
    last_goal_id = most_recent_session.goal_id if most_recent_session else None
    last_topic_id = most_recent_session.topic_id if most_recent_session else None

    ranked: list[tuple[tuple[int, int, int, str], LearningCandidate]] = []

    for goal in active_goals:
        goal_topics = topics_by_goal[goal.id]
        eligible = [
            t
            for t in _eligible_leaf_topics(goal_topics)
            if f"learning_topic:{t.id}" not in dismissed
        ]
        if not eligible:
            continue

        goal_sessions = sessions_by_goal[goal.id]
        last_s = goal_sessions[0] if goal_sessions else None
        last_date = last_s.session_date if last_s else None
        days_since = _days_between(last_date, reference_date)
        is_last_goal = goal.id == last_goal_id

        # Pick the single best topic to represent this goal in candidate list (continuity first).
        in_prog = [t for t in eligible if t.status == "in_progress"]
        chosen: LearningTopicModel | None = None
        if last_topic_id and any(t.id == last_topic_id and t.status == "in_progress" for t in eligible):
            chosen = next(t for t in eligible if t.id == last_topic_id)
            reason = "continue_last_session"
            tier = 0
            recency_key = days_since if days_since is not None else 0
        elif in_prog:
            chosen = in_prog[0]
            reason = "continue_in_progress"
            tier = 1
            recency_key = days_since if days_since is not None else 999
        elif is_last_goal:
            chosen = eligible[0]
            reason = "next_in_roadmap"
            tier = 2
            recency_key = days_since if days_since is not None else 0
        else:
            chosen = eligible[0]
            if days_since is None or days_since >= 4:
                reason = "neglected_goal"
                tier = 3
                # Longer neglected sorts first (negative days_since).
                recency_key = -(days_since if days_since is not None else 999)
            else:
                reason = "next_in_roadmap"
                tier = 4
                recency_key = days_since

        parent_title = (
            topics_by_id[chosen.parent_topic_id].title
            if chosen.parent_topic_id and chosen.parent_topic_id in topics_by_id
            else None
        )
        candidate = LearningCandidate(
            goal_id=goal.id,
            goal_name=goal.name,
            topic_id=chosen.id,
            topic_title=chosen.title,
            parent_title=parent_title,
            topic_status=chosen.status,
            selection_reason=reason,
            last_session_date=last_date,
            days_since_last_session=days_since,
            is_last_studied_goal=is_last_goal,
        )
        ranked.append(((tier, recency_key, goal.sort_order, goal.name.lower()), candidate))

    ranked.sort(key=lambda item: item[0])
    return [c for _, c in ranked]
