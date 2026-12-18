import { Link, useLocation as useRouterLocation, useParams } from "react-router";

import {
  RoleTypes,
  type CurrentUser,
  type StoredOpportunity,
  type StoredParticipant,
} from "../api/client";
import {
  useCancelParticipant,
  useLocation,
  useMe,
  useOpportunity,
  useParticipants,
  useRegister,
} from "../api/queries";
import { hasRole } from "../auth";
import { CapacityBadge } from "../components/CapacityBadge";
import { ErrorMessage } from "../components/forms";
import { formatRange } from "../lib/dates";
import { availability, registrationFor } from "../lib/participants";

export function OpportunityDetail() {
  const id = Number(useParams().id);
  const opportunity = useOpportunity(id);
  const location = useLocation(opportunity.data?.location_id ?? 0, opportunity.isSuccess);
  const participants = useParticipants();
  const me = useMe();

  if (opportunity.isPending) {
    return <p className="muted">Loading…</p>;
  }

  if (opportunity.isError) {
    return <ErrorMessage error={opportunity.error} />;
  }

  const o = opportunity.data;
  const a = participants.data ? availability(o, participants.data.counts) : undefined;

  return (
    <article className="detail">
      <p>
        <Link to="/">← All opportunities</Link>
      </p>
      <h1>{o.title}</h1>
      {o.cancelled && <p className="badge full">This opportunity has been cancelled</p>}
      <p className="muted">{formatRange(o.start, o.end)}</p>
      {location.data && (
        <address>
          <strong>{location.data.name}</strong>
          <br />
          {location.data.address}
          <br />
          {location.data.city}, {location.data.state} {location.data.postal_code}
        </address>
      )}
      {a && (
        <p>
          <CapacityBadge availability={a} /> {a.approved} of {o.capacity} registered
        </p>
      )}

      <RegistrationPanel
        opportunity={o}
        me={me.data}
        participants={participants.data?.participants}
      />

      <div className="description">{o.description}</div>
      {o.notes && (
        <>
          <h2>Notes</h2>
          <div className="description">{o.notes}</div>
        </>
      )}

      {hasRole(me.data, RoleTypes.MANAGER) && (
        <p>
          <Link to={`/manage/opportunities/${o.id}/edit`}>Edit this opportunity</Link>
        </p>
      )}
    </article>
  );
}

function RegistrationPanel({
  opportunity,
  me,
  participants,
}: {
  opportunity: StoredOpportunity;
  me: CurrentUser | null | undefined;
  participants: StoredParticipant[] | undefined;
}) {
  const here = useRouterLocation();
  const register = useRegister();
  const cancel = useCancelParticipant();

  if (opportunity.cancelled || !opportunity.open) {
    return <p className="panel muted">Registration is closed.</p>;
  }

  if (!me) {
    const next = encodeURIComponent(here.pathname);

    return (
      <p className="panel">
        <Link to={`/signin?next=${next}`}>Sign in</Link> or{" "}
        <Link to={`/signup?next=${next}`}>create an account</Link> to register.
      </p>
    );
  }

  if (!participants) {
    return null;
  }

  const registration = registrationFor(participants, me.id, opportunity.id);

  if (registration) {
    return (
      <div className="panel">
        <p>
          {registration.approved
            ? "You're registered. See you there!"
            : "You're on the waitlist. We'll email you if a spot opens up."}
        </p>
        <button
          className="secondary"
          disabled={cancel.isPending}
          onClick={() => cancel.mutate(registration.id)}
        >
          {registration.approved ? "Cancel my registration" : "Leave the waitlist"}
        </button>
        <ErrorMessage error={cancel.error} />
      </div>
    );
  }

  return (
    <div className="panel">
      <button
        disabled={register.isPending}
        onClick={() => register.mutate({ user_id: me.id, opportunity_id: opportunity.id })}
      >
        {register.isPending ? "Registering…" : "Register"}
      </button>
      <ErrorMessage error={register.error} />
    </div>
  );
}
