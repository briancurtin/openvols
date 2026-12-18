import { NavLink } from "react-router";

import { RoleTypes } from "../../api/client";
import { useMe } from "../../api/queries";
import { hasRole } from "../../auth";

export function ManageTabs() {
  const me = useMe();

  return (
    <nav className="tabs">
      <NavLink to="/manage/opportunities">Opportunities</NavLink>
      {hasRole(me.data, RoleTypes.ADMIN) && <NavLink to="/manage/locations">Locations</NavLink>}
      {hasRole(me.data, RoleTypes.SUPER_ADMIN) && <NavLink to="/manage/people">People</NavLink>}
    </nav>
  );
}
