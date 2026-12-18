/**
 * Typed access to the OpenVols REST API.
 *
 * Types come from docs/openapi.json via `npm run gen:api`, so a backend model
 * change surfaces here as a compile error instead of a runtime surprise.
 */
import createClient from "openapi-fetch";

import type { components, paths } from "./schema";

export type Schemas = components["schemas"];
export type CurrentUser = Schemas["CurrentUser"];
export type User = Schemas["User"];
export type StoredUser = Schemas["StoredUser"];
export type Location = Schemas["Location"];
export type StoredLocation = Schemas["StoredLocation"];
export type Opportunity = Schemas["Opportunity"];
export type StoredOpportunity = Schemas["StoredOpportunity"];
export type StoredParticipant = Schemas["StoredParticipant"];
export type ParticipantCount = Schemas["ParticipantCount"];
export type RoleType = Schemas["RoleType"];
export type StoredRole = Schemas["StoredRole"];

export const RoleTypes = { USER: 0, MANAGER: 1, ADMIN: 2, SUPER_ADMIN: 99 } as const;

// Same-origin: in development Vite proxies /api to uvicorn, and in production
// the UI is expected to be served alongside the API.
export const api = createClient<paths>({ baseUrl: "", credentials: "same-origin" });

type ValidationIssue = { loc: (string | number)[]; msg: string };

/**
 * A non-2xx response, carrying FastAPI's `detail`.
 *
 * `detail` is a string for errors raised by the app (404, 409, 401...), and a
 * list of issues for request validation failures (422).
 */
export class ApiError extends Error {
  readonly status: number;
  readonly detail: unknown;

  constructor(status: number, detail: unknown) {
    super(ApiError.describe(status, detail));
    this.status = status;
    this.detail = detail;
  }

  /** Validation messages keyed by field name, for display next to inputs. */
  get fieldErrors(): Record<string, string> {
    if (!Array.isArray(this.detail)) {
      return {};
    }

    const errors: Record<string, string> = {};
    for (const issue of this.detail as ValidationIssue[]) {
      // loc looks like ["body", "first_name"]; model-level validators put
      // nothing after "body", so those land under the "" key.
      const field = issue.loc.slice(1).join(".");
      errors[field] = errors[field] ? `${errors[field]}; ${issue.msg}` : issue.msg;
    }

    return errors;
  }

  private static describe(status: number, detail: unknown): string {
    // The UI only offers what the user's role allows, so a 403 means the role
    // changed under them or they followed a link; the API's wording is for
    // developers.
    if (status === 403) {
      return "You don't have permission to do that.";
    }

    if (typeof detail === "string") {
      return detail;
    }

    if (Array.isArray(detail)) {
      return (detail as ValidationIssue[]).map((issue) => issue.msg).join("; ");
    }

    return `Request failed with status ${status}`;
  }
}

/** Turn an openapi-fetch result into its data, or throw an ApiError. */
export async function unwrap<T>(
  request: Promise<{ data?: T; error?: unknown; response: Response }>,
): Promise<T> {
  const { data, error, response } = await request;

  if (!response.ok) {
    const detail = (error as { detail?: unknown } | undefined)?.detail ?? error;
    throw new ApiError(response.status, detail);
  }

  return data as T;
}
