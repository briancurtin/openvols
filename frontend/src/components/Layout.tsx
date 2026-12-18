import { Link, NavLink, Outlet, useNavigate } from "react-router";

import { RoleTypes } from "../api/client";
import { useMe, useSignOut } from "../api/queries";
import { hasRole } from "../auth";

export function Layout() {
  const me = useMe();
  const signOut = useSignOut();
  const navigate = useNavigate();

  return (
    <>
      <header className="site-header">
        <Link to="/" className="brand">
          OpenVols
        </Link>
        <nav>
          <NavLink to="/" end>
            Opportunities
          </NavLink>
          {hasRole(me.data, RoleTypes.MANAGER) && <NavLink to="/manage/opportunities">Manage</NavLink>}
          {me.data ? (
            <>
              <NavLink to="/profile">{me.data.first_name}</NavLink>
              <button
                className="link"
                onClick={() => signOut.mutate(undefined, { onSuccess: () => navigate("/") })}
              >
                Sign out
              </button>
            </>
          ) : (
            !me.isPending && <NavLink to="/signin">Sign in</NavLink>
          )}
        </nav>
      </header>
      <main>
        <Outlet />
      </main>
    </>
  );
}
