/**
 * Route guards built on the current-user query.
 *
 * These only decide what the UI offers; the API is the authority on access.
 */
import type { ReactNode } from "react";
import { Navigate, useLocation } from "react-router";

import { RoleTypes, type CurrentUser, type RoleType } from "./api/client";
import { useMe } from "./api/queries";

/**
 * Whether the user holds `minimum` or a role above it. Roles are ordered, and
 * each includes those below, matching the API's checks.
 */
export function hasRole(user: CurrentUser | null | undefined, minimum: RoleType): boolean {
  return (user?.role ?? RoleTypes.USER) >= minimum;
}

export function RequireAuth({ children }: { children: ReactNode }) {
  const me = useMe();
  const location = useLocation();

  if (me.isPending) {
    return <p className="muted">Loading…</p>;
  }

  if (!me.data) {
    const next = encodeURIComponent(location.pathname + location.search);

    return <Navigate to={`/signin?next=${next}`} replace />;
  }

  return children;
}

export function RequireRole({ minimum, children }: { minimum: RoleType; children: ReactNode }) {
  const me = useMe();

  return (
    <RequireAuth>{hasRole(me.data, minimum) ? children : <Navigate to="/" replace />}</RequireAuth>
  );
}
