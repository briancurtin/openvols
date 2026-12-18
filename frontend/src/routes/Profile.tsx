import { Link } from "react-router";

import type { CurrentUser, User } from "../api/client";
import {
  useCancelParticipant,
  useMe,
  useOpportunities,
  useParticipants,
  useUpdateUser,
} from "../api/queries";
import { ErrorMessage } from "../components/forms";
import { UserForm } from "../components/UserForm";
import { formatRange } from "../lib/dates";

export function Profile() {
  const me = useMe();

  // RequireAuth guarantees a user by the time this renders.
  if (!me.data) {
    return null;
  }

  return (
    <section className="narrow">
      <h1>Your profile</h1>
      <ProfileForm me={me.data} />
      <h2>Your registrations</h2>
      <Registrations userId={me.data.id} />
    </section>
  );
}

function ProfileForm({ me }: { me: CurrentUser }) {
  const update = useUpdateUser();
  const initial: User = {
    first_name: me.first_name,
    last_name: me.last_name,
    email: me.email,
    email_reminders: me.email_reminders,
    phone: me.phone ?? null,
    phone_reminders: me.phone_reminders,
  };

  return (
    <>
      <UserForm
        initial={initial}
        submitLabel="Save"
        pending={update.isPending}
        error={update.error}
        onSubmit={(user) => update.mutate({ id: me.id, user })}
      />
      {update.isSuccess && <p className="success">Saved.</p>}
    </>
  );
}

function Registrations({ userId }: { userId: number }) {
  const participants = useParticipants();
  const opportunities = useOpportunities();
  const cancel = useCancelParticipant();

  if (participants.isPending || opportunities.isPending) {
    return <p className="muted">Loading…</p>;
  }

  // A manager gets everyone's rows, so this still filters to the user's own.
  const mine = (participants.data?.participants ?? []).filter(
    (p) => p.user_id === userId && !p.cancelled,
  );

  if (mine.length === 0) {
    return (
      <p className="muted">
        You haven't registered for anything yet. <Link to="/">Find an opportunity</Link>
      </p>
    );
  }

  return (
    <>
      <ul className="list">
        {mine.map((p) => {
          const o = opportunities.data?.find((o) => o.id === p.opportunity_id);

          return (
            <li key={p.id}>
              <div>
                {o ? <Link to={`/opportunities/${o.id}`}>{o.title}</Link> : "Opportunity"}
                {o && <div className="muted">{formatRange(o.start, o.end)}</div>}
              </div>
              <span className={p.approved ? "badge open" : "badge full"}>
                {p.approved ? "Registered" : "Waitlisted"}
              </span>
              <button
                className="secondary"
                disabled={cancel.isPending}
                onClick={() => cancel.mutate(p.id)}
              >
                Cancel
              </button>
            </li>
          );
        })}
      </ul>
      <ErrorMessage error={cancel.error} />
    </>
  );
}
