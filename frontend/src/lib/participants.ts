/**
 * Read-only views over participant rows, for display.
 *
 * Approval and waitlist decisions are made by the backend's registration
 * engine; these only count what it decided.
 */
import type { StoredOpportunity, StoredParticipant } from "../api/client";

export type Roster = {
  approved: StoredParticipant[];
  /** Waitlisted participants in FIFO order: the next to be promoted is first. */
  waitlisted: StoredParticipant[];
  spotsLeft: number;
};

export function roster(
  opportunity: StoredOpportunity,
  participants: StoredParticipant[],
): Roster {
  const active = participants.filter(
    (p) => p.opportunity_id === opportunity.id && !p.cancelled,
  );
  const approved = active.filter((p) => p.approved);
  const waitlisted = active.filter((p) => !p.approved).sort(byRegistration);

  return {
    approved,
    waitlisted,
    spotsLeft: Math.max(0, opportunity.capacity - approved.length),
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
