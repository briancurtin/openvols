/**
 * Shared form pieces. Each field shows the server's validation message for
 * its name, so the backend stays the single source of validation rules.
 */
import type { InputHTMLAttributes, ReactNode, TextareaHTMLAttributes } from "react";

import { ApiError } from "../api/client";

type FieldProps = {
  label: string;
  name: string;
  error?: string;
  hint?: ReactNode;
};

export function TextField({
  label,
  name,
  error,
  hint,
  ...input
}: FieldProps & InputHTMLAttributes<HTMLInputElement>) {
  return (
    <label className="field">
      <span>{label}</span>
      <input name={name} aria-invalid={error ? true : undefined} {...input} />
      {hint && <small className="muted">{hint}</small>}
      {error && <small className="error">{error}</small>}
    </label>
  );
}

export function TextAreaField({
  label,
  name,
  error,
  hint,
  ...textarea
}: FieldProps & TextareaHTMLAttributes<HTMLTextAreaElement>) {
  return (
    <label className="field">
      <span>{label}</span>
      <textarea name={name} aria-invalid={error ? true : undefined} {...textarea} />
      {hint && <small className="muted">{hint}</small>}
      {error && <small className="error">{error}</small>}
    </label>
  );
}

export function CheckboxField({
  label,
  name,
  error,
  ...input
}: FieldProps & InputHTMLAttributes<HTMLInputElement>) {
  return (
    <label className="field checkbox">
      <input type="checkbox" name={name} {...input} />
      <span>{label}</span>
      {error && <small className="error">{error}</small>}
    </label>
  );
}

/**
 * A request failure. Field-level 422 messages are shown by the fields
 * themselves, so here only what no field owns is listed.
 */
export function ErrorMessage({ error, fields = [] }: { error: unknown; fields?: string[] }) {
  if (!error) {
    return null;
  }

  if (error instanceof ApiError && Array.isArray(error.detail)) {
    const unowned = Object.entries(error.fieldErrors).filter(([field]) => !fields.includes(field));

    if (unowned.length === 0) {
      return <p className="error">Please fix the highlighted fields.</p>;
    }

    return (
      <ul className="error">
        {unowned.map(([field, message]) => (
          <li key={field}>{field ? `${field}: ${message}` : message}</li>
        ))}
      </ul>
    );
  }

  return <p className="error">{error instanceof Error ? error.message : String(error)}</p>;
}

export function fieldErrors(error: unknown): Record<string, string> {
  return error instanceof ApiError ? error.fieldErrors : {};
}
