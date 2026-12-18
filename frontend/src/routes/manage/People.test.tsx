import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { RoleTypes } from "../../api/client";
import { ManagePeople } from "./People";

const grant = vi.fn();
const revoke = vi.fn();

// The page's data comes only through these hooks, so stubbing them keeps the
// test about what it renders and which mutations it calls.
vi.mock("../../api/queries", () => ({
  useMe: () => ({ data: { id: 1, role: RoleTypes.SUPER_ADMIN } }),
  useUsers: () => ({
    data: [
      { id: 1, first_name: "Sam", last_name: "Super", email: "sam@example.org" },
      { id: 2, first_name: "Mo", last_name: "Manager", email: "mo@example.org" },
      { id: 3, first_name: "Val", last_name: "Volunteer", email: "val@example.org" },
    ],
  }),
  useRoles: () => ({
    data: [
      { id: 10, user_id: 1, type: RoleTypes.SUPER_ADMIN },
      { id: 11, user_id: 2, type: RoleTypes.MANAGER },
    ],
  }),
  useGrantRole: () => ({ mutate: grant, isPending: false }),
  useRevokeRole: () => ({ mutate: revoke, isPending: false }),
}));

function row(name: string): HTMLElement {
  return screen.getByText(name).closest("tr")!;
}

describe("ManagePeople", () => {
  // Vitest runs without globals, so Testing Library can't unmount on its own.
  afterEach(cleanup);

  beforeEach(() => {
    grant.mockClear();
    revoke.mockClear();
    render(
      <MemoryRouter>
        <ManagePeople />
      </MemoryRouter>,
    );
  });

  it("grants a role the user doesn't hold", () => {
    const select = within(row("Val Volunteer")).getByRole("combobox");

    fireEvent.change(select, { target: { value: String(RoleTypes.ADMIN) } });

    expect(grant).toHaveBeenCalledWith({ user_id: 3, type: RoleTypes.ADMIN });
  });

  it("offers only roles not already held", () => {
    const options = within(row("Mo Manager")).getAllByRole("option");

    expect(options.map((o) => o.textContent)).toEqual(["Grant…", "Admin", "Super admin"]);
  });

  it("revokes a role", () => {
    fireEvent.click(within(row("Mo Manager")).getByRole("button", { name: "Revoke Manager" }));

    expect(revoke).toHaveBeenCalledWith(11);
  });

  it("won't let a super admin revoke their own super admin role", () => {
    expect(within(row("Sam Super")).queryByRole("button")).toBeNull();
  });
});
