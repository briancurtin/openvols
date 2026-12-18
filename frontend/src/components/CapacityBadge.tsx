import type { Availability } from "../lib/participants";

export function CapacityBadge({ availability }: { availability: Availability }) {
  const { spotsLeft, waitlisted } = availability;

  if (spotsLeft > 0) {
    return (
      <span className="badge open">
        {spotsLeft} {spotsLeft === 1 ? "spot" : "spots"} left
      </span>
    );
  }

  return <span className="badge full">Full{waitlisted > 0 && ` · ${waitlisted} waitlisted`}</span>;
}
