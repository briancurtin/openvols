/**
 * Route guards built on the current-user query.
 *
 * These only decide what the UI offers; the API is the authority on access.
 */
import type { ReactNode } from "react";
import { Navigate, useLocation } from "react-router";

import { RoleTypes, type CurrentUser } from "./api/client";
import { useMe } from "./api/queries";

export function isManager(user: CurrentUser | null | undefined): boolean {
  return (user?.role ?? RoleTypes.USER) >= RoleTypes.MANAGER;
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

export function RequireManager({ children }: { children: ReactNode }) {
  const me = useMe();

  return (
    <RequireAuth>
      {isManager(me.data) ? children : <Navigate to="/" replace />}
    </RequireAuth>
  );
}
