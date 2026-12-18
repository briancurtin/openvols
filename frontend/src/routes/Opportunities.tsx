import { Link } from "react-router";

import type { StoredLocation, StoredOpportunity, StoredParticipant } from "../api/client";
import { useLocations, useOpportunities, useParticipants } from "../api/queries";
import { CapacityBadge } from "../components/CapacityBadge";
import { ErrorMessage } from "../components/forms";
import { formatRange } from "../lib/dates";
import { roster } from "../lib/participants";

export function Opportunities() {
  const opportunities = useOpportunities();
  const locations = useLocations();
  const participants = useParticipants();

  if (opportunities.isPending) {
    return <p className="muted">Loading opportunities…</p>;
  }

  if (opportunities.isError) {
    return <ErrorMessage error={opportunities.error} />;
  }

  // Private opportunities are reachable by link only, and past or cancelled
  // ones aren't something to sign up for.
  const now = new Date().toISOString();
  const upcoming = opportunities.data
    .filter((o) => o.public && !o.cancelled && o.end > now)
    .sort((a, b) => a.start.localeCompare(b.start));

  return (
    <section>
      <h1>Upcoming opportunities</h1>
      {upcoming.length === 0 ? (
        <p className="muted">Nothing scheduled right now. Check back soon!</p>
      ) : (
        <ul className="cards">
          {upcoming.map((opportunity) => (
            <OpportunityCard
              key={opportunity.id}
              opportunity={opportunity}
              location={locations.data?.find((l) => l.id === opportunity.location_id)}
              participants={participants.data}
            />
          ))}
        </ul>
      )}
    </section>
  );
}

function OpportunityCard({
  opportunity,
  location,
  participants,
}: {
  opportunity: StoredOpportunity;
  location?: StoredLocation;
  participants?: StoredParticipant[];
}) {
  return (
    <li className="card">
      <Link to={`/opportunities/${opportunity.id}`}>
        <h2>{opportunity.title}</h2>
      </Link>
      <p className="muted">{formatRange(opportunity.start, opportunity.end)}</p>
      {location && (
        <p>
          {location.name} · {location.city}, {location.state}
        </p>
      )}
      {participants && <CapacityBadge roster={roster(opportunity, participants)} />}
    </li>
  );
}
