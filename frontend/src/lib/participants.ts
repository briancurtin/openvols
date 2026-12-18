/**
 * Read-only views over participation, for display.
 *
 * Approval and waitlist decisions are made by the backend's registration
 * engine; these only count what it decided.
 */
import type { ParticipantCount, StoredOpportunity, StoredParticipant } from "../api/client";

export type Availability = {
  approved: number;
  waitlisted: number;
  spotsLeft: number;
};

/** How full an opportunity is, from the counts every visitor can see. */
export function availability(
  opportunity: StoredOpportunity,
  counts: ParticipantCount[],
): Availability {
  // The API leaves out opportunities nobody is registered for.
  const count = counts.find((c) => c.opportunity_id === opportunity.id);
  const approved = count?.approved ?? 0;

  return {
    approved,
    waitlisted: count?.waitlisted ?? 0,
    spotsLeft: Math.max(0, opportunity.capacity - approved),
  };
}

export type Roster = {
  approved: StoredParticipant[];
  /** Waitlisted participants in FIFO order: the next to be promoted is first. */
  waitlisted: StoredParticipant[];
};

/** Who is registered for an opportunity. Needs every row, so it's for managers. */
export function roster(
  opportunity: StoredOpportunity,
  participants: StoredParticipant[],
): Roster {
  const active = participants.filter(
    (p) => p.opportunity_id === opportunity.id && !p.cancelled,
  );

  return {
    approved: active.filter((p) => p.approved),
    waitlisted: active.filter((p) => !p.approved).sort(byRegistration),
  };
}

/** The user's live (not cancelled) registration for an opportunity, if any. */
export function registrationFor(
  participants: StoredParticipant[],
  userId: number,
  opportunityId: number,
): StoredParticipant | undefined {
  return participants.find(
    (p) => p.user_id === userId && p.opportunity_id === opportunityId && !p.cancelled,
  );
}

function byRegistration(a: StoredParticipant, b: StoredParticipant): number {
  // created is set by the store; id is the tiebreaker and fallback since ids
  // are assigned in insertion order.
  const created = (a.created ?? "").localeCompare(b.created ?? "");

  return created !== 0 ? created : a.id - b.id;
}
