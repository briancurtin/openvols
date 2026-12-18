import { describe, expect, it } from "vitest";

import { RoleTypes, type CurrentUser } from "./api/client";
import { hasRole } from "./auth";

function user(role: CurrentUser["role"]): CurrentUser {
  return {
    id: 1,
    first_name: "Ada",
    last_name: "Admin",
    email: "ada@example.org",
    email_reminders: true,
    phone_reminders: false,
    role,
  };
}

describe("hasRole", () => {
  it("includes every role below the user's own", () => {
    expect(hasRole(user(RoleTypes.ADMIN), RoleTypes.MANAGER)).toBe(true);
    expect(hasRole(user(RoleTypes.ADMIN), RoleTypes.ADMIN)).toBe(true);
    expect(hasRole(user(RoleTypes.ADMIN), RoleTypes.SUPER_ADMIN)).toBe(false);
  });

  it("treats a signed-out visitor as a plain user", () => {
    expect(hasRole(null, RoleTypes.USER)).toBe(true);
    expect(hasRole(undefined, RoleTypes.MANAGER)).toBe(false);
  });
});
