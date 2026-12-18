import { useState, type FormEvent } from "react";
import { Link, useNavigate, useParams } from "react-router";

import { RoleTypes, type Opportunity, type StoredOpportunity, type StoredUser } from "../../api/client";
import {
  useLocations,
  useMe,
  useOpportunity,
  useParticipants,
  useSaveOpportunity,
  useUsers,
} from "../../api/queries";
import {
  CheckboxField,
  ErrorMessage,
  fieldErrors,
  TextAreaField,
  TextField,
} from "../../components/forms";
import { hasRole } from "../../auth";
import { fromInputValue, toInputValue } from "../../lib/dates";
import { roster } from "../../lib/participants";
import { ManageTabs } from "./ManageTabs";

const FIELDS = [
  "title",
  "description",
  "location_id",
  "start",
  "end",
  "capacity",
  "contact_id",
  "notes",
  "public",
  "open",
  "cancelled",
  "completed",
  "auto_approve_registrants",
  "auto_approve_waiters",
];

/** Create (no :id) or edit (with :id) an opportunity. */
export function OpportunityFormPage() {
  const params = useParams();
  const id = params.id === undefined ? undefined : Number(params.id);
  const existing = useOpportunity(id ?? 0, id !== undefined);
  const me = useMe();

  if (id !== undefined && existing.isPending) {
    return <p className="muted">Loading…</p>;
  }

  if (existing.isError) {
    return <ErrorMessage error={existing.error} />;
  }

  return (
    <section>
      <ManageTabs />
      <h1>{id === undefined ? "New opportunity" : "Edit opportunity"}</h1>
      <OpportunityForm
        id={id}
        initial={existing.data ?? blankOpportunity(me.data?.id ?? 0)}
      />
      {existing.data && <Roster opportunity={existing.data} />}
    </section>
  );
}

function blankOpportunity(contactId: number): Opportunity {
  return {
    title: "",
    description: "",
    location_id: 0,
    start: "",
    end: "",
    public: true,
    open: true,
    cancelled: false,
    completed: false,
    contact_id: contactId,
    capacity: 10,
    notes: "",
    auto_approve_registrants: true,
    auto_approve_waiters: true,
    agreement_ids: [],
  };
}

function OpportunityForm({ id, initial }: { id?: number; initial: Opportunity }) {
  // Stored fields (id, created, updated) aren't part of the request body.
  const [form, setForm] = useState<Opportunity>(() => toOpportunity(initial));
  const locations = useLocations();
  const users = useUsers();
  const me = useMe();
  const save = useSaveOpportunity();
  const navigate = useNavigate();
  const errors = fieldErrors(save.error);

  function set<K extends keyof Opportunity>(key: K, value: Opportunity[K]) {
    setForm({ ...form, [key]: value });
  }

  function submit(event: FormEvent) {
    event.preventDefault();
    save.mutate(
      { id, opportunity: form },
      { onSuccess: () => navigate("/manage/opportunities") },
    );
  }

  return (
    <form onSubmit={submit} className="form">
      <TextField
        label="Title"
        name="title"
        required
        minLength={10}
        value={form.title}
        onChange={(e) => set("title", e.target.value)}
        error={errors.title}
      />
      <TextAreaField
        label="Description"
        name="description"
        required
        minLength={100}
        rows={6}
        value={form.description}
        onChange={(e) => set("description", e.target.value)}
        hint={`${form.description.length}/100 characters minimum`}
        error={errors.description}
      />
      <label className="field">
        <span>Location</span>
        <select
          name="location_id"
          required
          value={form.location_id || ""}
          onChange={(e) => set("location_id", Number(e.target.value))}
        >
          <option value="" disabled>
            Choose a location
          </option>
          {locations.data?.map((l) => (
            <option key={l.id} value={l.id}>
              {l.name} ({l.city}, {l.state})
            </option>
          ))}
        </select>
        {locations.data?.length === 0 && (
          <small className="muted">
            No locations yet.{" "}
            {hasRole(me.data, RoleTypes.ADMIN) ? (
              <Link to="/manage/locations/new">Add one first.</Link>
            ) : (
              "Ask an admin to add one."
            )}
          </small>
        )}
        {errors.location_id && <small className="error">{errors.location_id}</small>}
      </label>
      <div className="row">
        <TextField
          label="Start"
          name="start"
          type="datetime-local"
          required
          value={toInputValue(form.start)}
          onChange={(e) => set("start", fromInputValue(e.target.value))}
          error={errors.start}
        />
        <TextField
          label="End"
          name="end"
          type="datetime-local"
          required
          value={toInputValue(form.end)}
          onChange={(e) => set("end", fromInputValue(e.target.value))}
          error={errors.end}
        />
      </div>
      <div className="row">
        <TextField
          label="Capacity"
          name="capacity"
          type="number"
          min={0}
          required
          value={form.capacity}
          onChange={(e) => set("capacity", Number(e.target.value))}
          error={errors.capacity}
        />
        <label className="field">
          <span>Contact</span>
          <select
            name="contact_id"
            required
            value={form.contact_id || ""}
            onChange={(e) => set("contact_id", Number(e.target.value))}
          >
            <option value="" disabled>
              Choose a contact
            </option>
            {users.data?.map((u) => (
              <option key={u.id} value={u.id}>
                {fullName(u)} ({u.email})
              </option>
            ))}
          </select>
          {errors.contact_id && <small className="error">{errors.contact_id}</small>}
        </label>
      </div>
      <TextAreaField
        label="Notes (optional)"
        name="notes"
        rows={3}
        value={form.notes ?? ""}
        onChange={(e) => set("notes", e.target.value)}
        error={errors.notes}
      />
      <fieldset>
        <legend>Settings</legend>
        <CheckboxField
          label="Listed publicly"
          name="public"
          checked={form.public}
          onChange={(e) => set("public", e.target.checked)}
        />
        <CheckboxField
          label="Open for registration"
          name="open"
          checked={form.open}
          onChange={(e) => set("open", e.target.checked)}
        />
        <CheckboxField
          label="Auto-approve registrants"
          name="auto_approve_registrants"
          checked={form.auto_approve_registrants}
          onChange={(e) => set("auto_approve_registrants", e.target.checked)}
        />
        <CheckboxField
          label="Auto-promote from the waitlist"
          name="auto_approve_waiters"
          checked={form.auto_approve_waiters}
          onChange={(e) => set("auto_approve_waiters", e.target.checked)}
        />
        <CheckboxField
          label="Cancelled"
          name="cancelled"
          checked={form.cancelled}
          onChange={(e) => set("cancelled", e.target.checked)}
        />
        <CheckboxField
          label="Completed"
          name="completed"
          checked={form.completed}
          onChange={(e) => set("completed", e.target.checked)}
        />
      </fieldset>
      <ErrorMessage error={save.error} fields={FIELDS} />
      <div className="toolbar">
        <button type="submit" disabled={save.isPending}>
          {save.isPending ? "Saving…" : "Save"}
        </button>
        <Link to="/manage/opportunities">Cancel</Link>
      </div>
    </form>
  );
}

function Roster({ opportunity }: { opportunity: StoredOpportunity }) {
  const participants = useParticipants();
  const users = useUsers();

  if (!participants.data) {
    return null;
  }

  const r = roster(opportunity, participants.data.participants);
  const name = (userId: number) => {
    const user = users.data?.find((u) => u.id === userId);

    return user ? `${fullName(user)} (${user.email})` : `User ${userId}`;
  };

  return (
    <>
      <h2>
        Registered ({r.approved.length}/{opportunity.capacity})
      </h2>
      {r.approved.length === 0 ? (
        <p className="muted">Nobody yet.</p>
      ) : (
        <ul className="list">
          {r.approved.map((p) => (
            <li key={p.id}>{name(p.user_id)}</li>
          ))}
        </ul>
      )}
      <h2>Waitlist ({r.waitlisted.length})</h2>
      {r.waitlisted.length === 0 ? (
        <p className="muted">Empty.</p>
      ) : (
        <ol className="list">
          {r.waitlisted.map((p) => (
            <li key={p.id}>{name(p.user_id)}</li>
          ))}
        </ol>
      )}
    </>
  );
}

function toOpportunity(o: Opportunity | StoredOpportunity): Opportunity {
  return {
    title: o.title,
    description: o.description,
    location_id: o.location_id,
    start: o.start,
    end: o.end,
    public: o.public,
    open: o.open,
    cancelled: o.cancelled,
    completed: o.completed,
    contact_id: o.contact_id,
    capacity: o.capacity,
    notes: o.notes ?? "",
    auto_approve_registrants: o.auto_approve_registrants,
    auto_approve_waiters: o.auto_approve_waiters,
    agreement_ids: o.agreement_ids ?? [],
  };
}

function fullName(user: StoredUser): string {
  return `${user.first_name} ${user.last_name}`;
}
