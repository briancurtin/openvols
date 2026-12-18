import type { Roster } from "../lib/participants";

export function CapacityBadge({ roster }: { roster: Roster }) {
  if (roster.spotsLeft > 0) {
    return (
      <span className="badge open">
        {roster.spotsLeft} {roster.spotsLeft === 1 ? "spot" : "spots"} left
      </span>
    );
  }

  return (
    <span className="badge full">
      Full{roster.waitlisted.length > 0 && ` · ${roster.waitlisted.length} waitlisted`}
    </span>
  );
}
