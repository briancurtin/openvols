import { describe, expect, it } from "vitest";

import { ApiError, unwrap } from "./client";

describe("ApiError", () => {
  it("uses a string detail as its message", () => {
    const error = new ApiError(404, "opportunity 3 not found");

    expect(error.message).toBe("opportunity 3 not found");
    expect(error.fieldErrors).toEqual({});
  });

  it("words a 403 for people rather than echoing the API", () => {
    const error = new ApiError(403, "requires the admin role");

    expect(error.message).toBe("You don't have permission to do that.");
    expect(error.detail).toBe("requires the admin role");
  });

  it("keys 422 issues by field, and model-level issues by empty string", () => {
    const error = new ApiError(422, [
      { loc: ["body", "first_name"], msg: "too short" },
      { loc: ["body", "first_name"], msg: "required" },
      { loc: ["body"], msg: "end must be after start" },
    ]);

    expect(error.fieldErrors).toEqual({
      first_name: "too short; required",
      "": "end must be after start",
    });
    expect(error.message).toBe("too short; required; end must be after start");
  });
});

describe("unwrap", () => {
  it("returns data for a 2xx", async () => {
    const response = new Response(null, { status: 200 });

    await expect(unwrap(Promise.resolve({ data: { id: 1 }, response }))).resolves.toEqual({
      id: 1,
    });
  });

  it("throws ApiError carrying FastAPI's detail", async () => {
    const response = new Response(null, { status: 409 });
    const request = Promise.resolve({ error: { detail: "already registered" }, response });

    await expect(unwrap(request)).rejects.toMatchObject({
      status: 409,
      message: "already registered",
    });
  });
});
