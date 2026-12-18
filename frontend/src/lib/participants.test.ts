import { describe, expect, it } from "vitest";

import type { StoredOpportunity, StoredParticipant } from "../api/client";
import { availability, registrationFor, roster } from "./participants";

const opportunity = { id: 1, capacity: 2 } as StoredOpportunity;

function participant(overrides: Partial<StoredParticipant>): StoredParticipant {
  return {
    id: 1,
    user_id: 1,
    opportunity_id: 1,
    approved: true,
    cancelled: false,
    attended: false,
    ...overrides,
  };
}

describe("roster", () => {
  it("counts only active participants of this opportunity", () => {
    const r = roster(opportunity, [
      participant({ id: 1 }),
      participant({ id: 2, approved: false, cancelled: true }),
      participant({ id: 3, opportunity_id: 2 }),
    ]);

    expect(r.approved.map((p) => p.id)).toEqual([1]);
    expect(r.waitlisted).toEqual([]);
  });

  it("orders the waitlist first come, first served", () => {
    const r = roster(opportunity, [
      participant({ id: 5, approved: false, created: "2027-01-02T00:00:00Z" }),
      participant({ id: 4, approved: false, created: "2027-01-01T00:00:00Z" }),
    ]);

    expect(r.waitlisted.map((p) => p.id)).toEqual([4, 5]);
  });

});

describe("availability", () => {
  it("reads this opportunity's counts", () => {
    const counts = [
      { opportunity_id: 2, approved: 2, waitlisted: 0 },
      { opportunity_id: 1, approved: 1, waitlisted: 3 },
    ];

    expect(availability(opportunity, counts)).toEqual({
      approved: 1,
      waitlisted: 3,
      spotsLeft: 1,
    });
  });

  it("treats a missing count as nobody registered", () => {
    expect(availability(opportunity, [])).toEqual({ approved: 0, waitlisted: 0, spotsLeft: 2 });
  });

  it("never reports negative spots", () => {
    const counts = [{ opportunity_id: 1, approved: 3, waitlisted: 0 }];

    expect(availability(opportunity, counts).spotsLeft).toBe(0);
  });
});

describe("registrationFor", () => {
  it("ignores cancelled registrations", () => {
    const rows = [participant({ id: 1, approved: false, cancelled: true })];

    expect(registrationFor(rows, 1, 1)).toBeUndefined();
  });

  it("finds the user's active registration", () => {
    const rows = [participant({ id: 1, user_id: 2 }), participant({ id: 2, user_id: 1 })];

    expect(registrationFor(rows, 1, 1)?.id).toBe(2);
  });
});
