import { Link } from "react-router";

import { useLocations, useOpportunities, useParticipants } from "../../api/queries";
import { ErrorMessage } from "../../components/forms";
import { formatRange } from "../../lib/dates";
import { availability } from "../../lib/participants";
import { ManageTabs } from "./ManageTabs";

export function ManageOpportunities() {
  const opportunities = useOpportunities();
  const locations = useLocations();
  const participants = useParticipants();

  return (
    <section>
      <ManageTabs />
      <div className="toolbar">
        <h1>Opportunities</h1>
        <Link className="button" to="/manage/opportunities/new">
          New opportunity
        </Link>
      </div>
      {opportunities.isPending && <p className="muted">Loading…</p>}
      <ErrorMessage error={opportunities.error} />
      {opportunities.data && (
        <table>
          <thead>
            <tr>
              <th>Title</th>
              <th>When</th>
              <th>Location</th>
              <th>Registered</th>
              <th>Status</th>
            </tr>
          </thead>
          <tbody>
            {[...opportunities.data]
              .sort((a, b) => b.start.localeCompare(a.start))
              .map((o) => {
                const a = participants.data
                  ? availability(o, participants.data.counts)
                  : undefined;
                const location = locations.data?.find((l) => l.id === o.location_id);

                return (
                  <tr key={o.id}>
                    <td>
                      <Link to={`/manage/opportunities/${o.id}/edit`}>{o.title}</Link>
                    </td>
                    <td>{formatRange(o.start, o.end)}</td>
                    <td>{location?.name ?? "—"}</td>
                    <td>
                      {a ? `${a.approved}/${o.capacity}` : "—"}
                      {a && a.waitlisted > 0 && ` (+${a.waitlisted} waiting)`}
                    </td>
                    <td>
                      {[
                        o.cancelled && "cancelled",
                        o.completed && "completed",
                        !o.public && "private",
                        !o.open && "closed",
                      ]
                        .filter(Boolean)
                        .join(", ") || "open"}
                    </td>
                  </tr>
                );
              })}
          </tbody>
        </table>
      )}
    </section>
  );
}
