/**
 * The User fields, shared by sign up and profile editing. The API's update
 * replaces the whole User, so both submit every field.
 */
import { useState, type FormEvent } from "react";

import type { User } from "../api/client";
import { CheckboxField, ErrorMessage, fieldErrors, TextField } from "./forms";

const FIELDS = ["first_name", "last_name", "email", "phone", "email_reminders", "phone_reminders"];

export const emptyUser: User = {
  first_name: "",
  last_name: "",
  email: "",
  email_reminders: true,
  phone: null,
  phone_reminders: false,
};

export function UserForm({
  initial,
  submitLabel,
  pending,
  error,
  onSubmit,
}: {
  initial: User;
  submitLabel: string;
  pending: boolean;
  error: unknown;
  onSubmit: (user: User) => void;
}) {
  const [user, setUser] = useState<User>(initial);
  const errors = fieldErrors(error);
  const hasPhone = Boolean(user.phone);

  function submit(event: FormEvent) {
    event.preventDefault();
    onSubmit({ ...user, phone: user.phone || null });
  }

  return (
    <form onSubmit={submit} className="form">
      <div className="row">
        <TextField
          label="First name"
          name="first_name"
          required
          value={user.first_name}
          onChange={(e) => setUser({ ...user, first_name: e.target.value })}
          error={errors.first_name}
        />
        <TextField
          label="Last name"
          name="last_name"
          required
          value={user.last_name}
          onChange={(e) => setUser({ ...user, last_name: e.target.value })}
          error={errors.last_name}
        />
      </div>
      <TextField
        label="Email"
        name="email"
        type="email"
        required
        value={user.email}
        onChange={(e) => setUser({ ...user, email: e.target.value })}
        error={errors.email}
      />
      <TextField
        label="Phone (optional, US only)"
        name="phone"
        type="tel"
        value={user.phone ?? ""}
        // Text reminders need a phone number, so clearing one turns them off.
        onChange={(e) =>
          setUser({
            ...user,
            phone: e.target.value,
            phone_reminders: e.target.value ? user.phone_reminders : false,
          })
        }
        error={errors.phone}
      />
      <CheckboxField
        label="Email me reminders before opportunities"
        name="email_reminders"
        checked={user.email_reminders}
        onChange={(e) => setUser({ ...user, email_reminders: e.target.checked })}
      />
      <CheckboxField
        label="Text me reminders before opportunities"
        name="phone_reminders"
        checked={user.phone_reminders}
        disabled={!hasPhone}
        onChange={(e) => setUser({ ...user, phone_reminders: e.target.checked })}
      />
      <ErrorMessage error={error} fields={FIELDS} />
      <button type="submit" disabled={pending}>
        {pending ? "Saving…" : submitLabel}
      </button>
    </form>
  );
}
