import type { Schemas } from "@handball/api-client";
import { isOpen, type CandidateList, type CandidateSide } from "./goal-candidates";

/** Moments the video analysis proposes as shots (shot-candidates): the coach says who shot and
 * how it ended, or takes the official report's entry for that moment with one key. Same table and
 * review endpoint as the goal candidates. */
export type ShotOutcome = "goal" | "save" | "miss" | "post" | "blocked";
export type ShotCandidate = CandidateList["candidates"][number];
export type ReportShot = Schemas["OfficialShot"];
export type ShotFilter = "report" | "open" | "all";
export const OUTCOMES: ShotOutcome[] = ["goal", "save", "miss", "post", "blocked"];

/** The tagger's letters for the same outcomes, so a coach learns them once. */
export const OUTCOME_KEY: Record<ShotOutcome, string> = { goal: "G", save: "S", miss: "M", post: "P", blocked: "B" };

export type ShotKeyAction =
  | { kind: "side"; side: CandidateSide }
  | { kind: "outcome"; outcome: ShotOutcome }
  | { kind: "accept" | "reject" | "undo" | "play" | "next" | "prev" | "first" | "last" };

const KEYS: Record<string, ShotKeyAction> = {
  "1": { kind: "side", side: "own" },
  "2": { kind: "side", side: "opponent" },
  g: { kind: "outcome", outcome: "goal" },
  s: { kind: "outcome", outcome: "save" },
  m: { kind: "outcome", outcome: "miss" },
  p: { kind: "outcome", outcome: "post" },
  b: { kind: "outcome", outcome: "blocked" },
  Enter: { kind: "accept" },
  x: { kind: "reject" },
  Delete: { kind: "reject" },
  u: { kind: "undo" },
  Backspace: { kind: "undo" },
  r: { kind: "play" },
  " ": { kind: "play" },
  ArrowDown: { kind: "next" },
  ArrowUp: { kind: "prev" },
  Home: { kind: "first" },
  End: { kind: "last" },
};

export function shotKeyAction(key: string): ShotKeyAction | null {
  return KEYS[key] ?? KEYS[key.toLowerCase()] ?? null;
}

const asSide = (s: string | null | undefined): CandidateSide | null => (s === "own" || s === "opponent" ? s : null);
const asOutcome = (o: string | null | undefined): ShotOutcome | null => (OUTCOMES as string[]).includes(o ?? "") ? (o as ShotOutcome) : null;

/** The team the answer is for before the coach picks one: the report's, else the analysis'. */
export function defaultSide(c: ShotCandidate): CandidateSide | null {
  return asSide(c.suggestion?.side) ?? c.suggested_side;
}

/** "report": the open moments with a report entry (any rate: they are roughly the logged shots);
 * "open": what still needs a click at this rate; "all": also what was decided or is known. */
export function visibleShots(list: CandidateList, rate: number, filter: ShotFilter): ShotCandidate[] {
  return list.candidates.filter((c) =>
    filter === "report"
      ? isOpen(c) && c.suggestion != null
      : filter === "open"
        ? isOpen(c) && c.rate <= rate
        : c.rate <= rate || c.status !== "open",
  );
}

/** How an answer was given and how long its question was on the screen (the review log). */
export type ReviewVia = "key" | "tap" | "swipe";
export type ReviewMeta = { shown_ms?: number; via?: ReviewVia };

export type ShotReviewBody = (
  | { status: "confirmed" } // pins the report's suggestion
  | { status: "confirmed"; side: CandidateSide; outcome: ShotOutcome | "unknown" } // «unknown»: a shot, its outcome open
  | { status: "rejected" }
  | { status: null }
) &
  ReviewMeta;

/** The review an answer sends. With the report's side and outcome the entry is pinned (one event,
 * the report's player); anything else is the coach's own shot. Null when no team is known yet. */
export function shotAnswer(c: ShotCandidate, side: CandidateSide | null, outcome: ShotOutcome | "accept"): ShotReviewBody | null {
  const s = c.suggestion;
  if (outcome === "accept") return s ? { status: "confirmed" } : null;
  const who = side ?? defaultSide(c);
  if (!who) return null;
  if (s && asSide(s.side) === who && asOutcome(s.outcome) === outcome) return { status: "confirmed" };
  return { status: "confirmed", side: who, outcome };
}

/** The list with one answer applied, for an optimistic update of the cached list. */
export function withShotReview(list: CandidateList, id: string, body: ShotReviewBody): CandidateList {
  const candidates = list.candidates.map((c): ShotCandidate => {
    if (c.id !== id) return c;
    if (body.status !== "confirmed") return { ...c, status: body.status ?? "open", side: null, outcome: null };
    const side = "side" in body ? body.side : asSide(c.suggestion?.side);
    const outcome = "outcome" in body ? (body.outcome === "unknown" ? null : body.outcome) : asOutcome(c.suggestion?.outcome);
    return { ...c, status: "confirmed", side, outcome };
  });
  const open = candidates.filter(isOpen);
  return {
    ...list,
    candidates,
    counts: {
      ...list.counts,
      open: open.length,
      open_by_rate: Object.fromEntries(list.rates.map((r) => [String(r), open.filter((c) => c.rate <= r).length])),
      confirmed: candidates.filter((c) => c.status === "confirmed").length,
      rejected: candidates.filter((c) => c.status === "rejected").length,
      suggested: open.filter((c) => c.suggestion != null).length,
    },
  };
}

/** The answers of the quick review in Prüfen, in key order 1 to 5 ("none": not a shot; "shot": a
 * shot whose outcome cannot be seen, also W). */
export const QUICK_ANSWERS = ["goal", "save", "miss", "none", "shot"] as const;
export type QuickAnswer = (typeof QUICK_ANSWERS)[number];

const asked = (list: CandidateList, c: ShotCandidate) => c.known == null && c.rate <= list.default_rate;

/**
 * The shots the quick review asks, in its order: open moments at the list's default rate that
 * are not a shot known already (overlay, report, tagged), the most likely first (the analysis
 * score separates shots well, AUC 0.94 in #207), then by time: the shots come early, and the coach
 * sees when going on no longer pays. Taken once when it starts, so answered ones keep their place
 * for undo.
 */
export function quickQueue(list: CandidateList): ShotCandidate[] {
  return list.candidates.filter((c) => isOpen(c) && asked(list, c)).sort((a, b) => b.score - a.score || a.goal_ms - b.goal_ms);
}

/** How far the quick review is: suggestions still open, and shots confirmed so far (any way). */
export function quickTally(list: CandidateList): { open: number; shots: number } {
  return {
    open: list.candidates.filter((c) => isOpen(c) && asked(list, c)).length,
    shots: list.candidates.filter((c) => c.status === "confirmed").length,
  };
}

/**
 * The clip of a quick question around the analysis' moment: goal_ms lies mostly 1 to 4 s after
 * the real shot (analysis #181: median +3.1 s, 10 of 14 later than 1.5 s), so a loop from 1.5 s
 * before it often began after the shot. It runs from 6 s before to 2 s after (8 s, looped).
 */
export const QUICK_CLIP = { beforeMs: 6000, afterMs: 2000 } as const;

export function quickWindow(c: { goal_ms: number }): { start_ms: number; end_ms: number } {
  return { start_ms: Math.max(0, c.goal_ms - QUICK_CLIP.beforeMs), end_ms: c.goal_ms + QUICK_CLIP.afterMs };
}

/** The review a quick answer sends: «Kein Wurf» rejects, the outcomes go through shotAnswer
 * (the report's entry pinned when it says the same); null when no team is known yet. */
export function quickBody(c: ShotCandidate, side: CandidateSide | null, answer: QuickAnswer): ShotReviewBody | null {
  if (answer === "none") return { status: "rejected" };
  if (answer === "shot") {
    const who = side ?? defaultSide(c);
    return who ? { status: "confirmed", side: who, outcome: "unknown" } : null;
  }
  return shotAnswer(c, side, answer);
}

/** The team a quick question starts with: the analysis' (or report's) guess; without one the
 * team chosen last, marked as a suggestion; else none (the coach picks). */
export function startSide(c: ShotCandidate, last: CandidateSide | null): { side: CandidateSide | null; suggested: boolean } {
  const guess = defaultSide(c);
  return guess ? { side: guess, suggested: false } : { side: last, suggested: last != null };
}
