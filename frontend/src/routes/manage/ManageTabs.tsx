import { NavLink } from "react-router";

export function ManageTabs() {
  return (
    <nav className="tabs">
      <NavLink to="/manage/opportunities">Opportunities</NavLink>
      <NavLink to="/manage/locations">Locations</NavLink>
    </nav>
  );
}
