export function localDateIso(offsetDays = 0): string {
  const dt = new Date();
  dt.setHours(0, 0, 0, 0);
  dt.setDate(dt.getDate() + offsetDays);
  const y = dt.getFullYear();
  const m = String(dt.getMonth() + 1).padStart(2, "0");
  const d = String(dt.getDate()).padStart(2, "0");
  return `${y}-${m}-${d}`;
}

export function formatShortDate(iso: string): string {
  if (iso === localDateIso(0)) return "Today";
  if (iso === localDateIso(1)) return "Tomorrow";
  if (iso === localDateIso(7)) return "Next week";
  const [y, m, d] = iso.split("-").map(Number);
  if (!y || !m || !d) return iso;
  return new Date(y, m - 1, d).toLocaleDateString([], { month: "short", day: "numeric" });
}

const WEEKDAYS: Record<string, number> = {
  sunday: 0,
  sun: 0,
  monday: 1,
  mon: 1,
  tuesday: 2,
  tue: 2,
  tues: 2,
  wednesday: 3,
  wed: 3,
  thursday: 4,
  thu: 4,
  thur: 4,
  thurs: 4,
  friday: 5,
  fri: 5,
  saturday: 6,
  sat: 6,
};

const MONTHS: Record<string, number> = {
  jan: 0,
  january: 0,
  feb: 1,
  february: 1,
  mar: 2,
  march: 2,
  apr: 3,
  april: 3,
  may: 4,
  jun: 5,
  june: 5,
  jul: 6,
  july: 6,
  aug: 7,
  august: 7,
  sep: 8,
  sept: 8,
  september: 8,
  oct: 9,
  october: 9,
  nov: 10,
  november: 10,
  dec: 11,
  december: 11,
};

const WD_ALT = Object.keys(WEEKDAYS).sort((a, b) => b.length - a.length).join("|");
const MO_ALT = Object.keys(MONTHS).sort((a, b) => b.length - a.length).join("|");

const RE_TIME = /(?:^|\s)(?:at\s+)?(\d{1,2})(?::(\d{2}))?\s*(am|pm)?\s*$/i;
const RE_IN_DAYS = /(?:^|\s)(?:due\s+)?in\s+(\d{1,3})\s+(day|days|week|weeks)\s*$/i;
const RE_NEXT_WEEK = /(?:^|\s)(?:due\s+)?next\s+week\s*$/i;
const RE_TODAY = /(?:^|\s)(?:due\s+|by\s+)?(today|tod)\s*$/i;
const RE_TOMORROW = /(?:^|\s)(?:due\s+|by\s+)?(tomorrow|tom|tmr)\s*$/i;
const RE_MONTH_DAY = new RegExp(
  `(?:^|\\s)(?:due\\s+|on\\s+|by\\s+)?(${MO_ALT})\\.?\\s+(\\d{1,2})(?:st|nd|rd|th)?\\s*$`,
  "i"
);
const RE_DAY_MONTH = new RegExp(
  `(?:^|\\s)(?:due\\s+|on\\s+|by\\s+)?(\\d{1,2})(?:st|nd|rd|th)?\\s+(${MO_ALT})\\.?\\s*$`,
  "i"
);
const RE_WEEKDAY = new RegExp(
  `(?:^|\\s)(?:due\\s+|on\\s+|by\\s+)?(?:(next|this)\\s+)?(${WD_ALT})\\s*$`,
  "i"
);

function dateToIso(dt: Date): string {
  const y = dt.getFullYear();
  const m = String(dt.getMonth() + 1).padStart(2, "0");
  const d = String(dt.getDate()).padStart(2, "0");
  return `${y}-${m}-${d}`;
}

export interface NaturalDatePreview {
  cleanedTitle: string;
  dueDate: string;
  label: string;
  matchedText: string;
}

/** Client-side live preview for ClickUp mirroring backend/app/services/natural_date.py. */
export function previewNaturalDate(rawTitle: string): NaturalDatePreview | null {
  let working = rawTitle.trim();
  if (!working) return null;

  const today = new Date();
  today.setHours(0, 0, 0, 0);
  const now = new Date();

  let parsedHour: number | null = null;
  let parsedMinute = 0;
  let timeText = "";

  const timeMatch = RE_TIME.exec(working);
  if (timeMatch) {
    const matched = timeMatch[0].trim();
    const hasAt = /^at\s+/i.test(matched);
    const minStr = timeMatch[2];
    const meridiem = (timeMatch[3] || "").toLowerCase();
    if (hasAt || minStr !== undefined || meridiem) {
      let hr = Number(timeMatch[1]);
      const min = minStr !== undefined ? Number(minStr) : 0;
      let valid = min >= 0 && min <= 59;
      if (meridiem) {
        valid = valid && hr >= 1 && hr <= 12;
        if (meridiem === "am") hr = hr === 12 ? 0 : hr;
        else hr = hr === 12 ? 12 : hr + 12;
      } else {
        valid = valid && hr >= 0 && hr <= 23;
      }
      if (valid) {
        parsedHour = hr;
        parsedMinute = min;
        timeText = matched;
        working = working.slice(0, timeMatch.index).replace(/[\s\-–—,:]+$/, "");
      }
    }
  }

  const checks: Array<[RegExp, (m: RegExpExecArray) => Date | null]> = [
    [
      RE_IN_DAYS,
      (m) => {
        const amt = Number(m[1]);
        const days = m[2].toLowerCase().startsWith("week") ? amt * 7 : amt;
        const dt = new Date(today);
        dt.setDate(dt.getDate() + days);
        return dt;
      },
    ],
    [
      RE_NEXT_WEEK,
      () => {
        const dt = new Date(today);
        dt.setDate(dt.getDate() + 7);
        return dt;
      },
    ],
    [RE_TODAY, () => new Date(today)],
    [
      RE_TOMORROW,
      () => {
        const dt = new Date(today);
        dt.setDate(dt.getDate() + 1);
        return dt;
      },
    ],
    [
      RE_MONTH_DAY,
      (m) => {
        const month = MONTHS[m[1].toLowerCase()];
        const day = Number(m[2]);
        let dt = new Date(today.getFullYear(), month, day);
        if (dt.getMonth() !== month) return null;
        if (dt < today) dt = new Date(today.getFullYear() + 1, month, day);
        return dt;
      },
    ],
    [
      RE_DAY_MONTH,
      (m) => {
        const day = Number(m[1]);
        const month = MONTHS[m[2].toLowerCase()];
        let dt = new Date(today.getFullYear(), month, day);
        if (dt.getMonth() !== month) return null;
        if (dt < today) dt = new Date(today.getFullYear() + 1, month, day);
        return dt;
      },
    ],
    [
      RE_WEEKDAY,
      (m) => {
        const mod = (m[1] || "").toLowerCase();
        const wd = WEEKDAYS[m[2].toLowerCase()];
        let delta = (wd - today.getDay() + 7) % 7;
        if (delta === 0) delta = 7;
        else if (mod === "next" && delta < 7) delta += 7;
        if (mod === "next" && delta > 13) delta -= 7;
        const dt = new Date(today);
        dt.setDate(dt.getDate() + delta);
        return dt;
      },
    ],
  ];

  let targetDate: Date | null = null;
  let cleaned = working;
  let dateText = "";

  for (const [regex, compute] of checks) {
    const match = regex.exec(working);
    if (!match) continue;
    const candidate = compute(match);
    if (!candidate) continue;
    targetDate = candidate;
    cleaned = working.slice(0, match.index).replace(/[\s\-–—,:]+$/, "");
    dateText = match[0].trim();
    break;
  }

  if (targetDate === null && parsedHour === null) return null;
  if (!cleaned) return null;

  if (targetDate === null && parsedHour !== null) {
    const candidate = new Date(today);
    candidate.setHours(parsedHour, parsedMinute, 0, 0);
    targetDate = candidate <= now ? new Date(today.getFullYear(), today.getMonth(), today.getDate() + 1) : new Date(today);
  }

  assertDate(targetDate);
  const iso = dateToIso(targetDate);
  let label = formatShortDate(iso);
  if (parsedHour !== null) {
    const t = new Date(today);
    t.setHours(parsedHour, parsedMinute, 0, 0);
    label = `${label} · ${t.toLocaleTimeString([], { hour: "numeric", minute: "2-digit" })}`;
  }

  return {
    cleanedTitle: cleaned,
    dueDate: iso,
    label,
    matchedText: [dateText, timeText].filter(Boolean).join(" "),
  };
}

function assertDate(dt: Date | null): asserts dt is Date {
  if (dt === null) throw new Error("Expected date");
}
