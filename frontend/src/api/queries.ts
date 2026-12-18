/**
 * Every server read and write the UI makes, as TanStack Query hooks.
 *
 * Pages never call `api` directly: keeping cache keys and invalidation in one
 * place means a mutation can't forget to refresh what it changed.
 */
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import {
  api,
  ApiError,
  unwrap,
  type CurrentUser,
  type Location,
  type Opportunity,
  type RoleType,
  type User,
} from "./client";

export const keys = {
  me: ["me"] as const,
  users: ["users"] as const,
  locations: ["locations"] as const,
  location: (id: number) => ["locations", id] as const,
  opportunities: ["opportunities"] as const,
  opportunity: (id: number) => ["opportunities", id] as const,
  participants: ["participants"] as const,
  roles: ["roles"] as const,
};

// ---- Auth ----

/** The signed-in user, or null when there is no valid session. */
export function useMe() {
  return useQuery({
    queryKey: keys.me,
    queryFn: async (): Promise<CurrentUser | null> => {
      try {
        return await unwrap(api.GET("/api/auth/me"));
      } catch (error) {
        // A 401 is the normal "signed out" answer, not a failure.
        if (error instanceof ApiError && error.status === 401) {
          return null;
        }

        throw error;
      }
    },
    staleTime: 5 * 60 * 1000,
  });
}

export function useRequestSignIn() {
  return useMutation({
    mutationFn: (email: string) => unwrap(api.POST("/api/auth/login", { body: { email } })),
  });
}

export function useValidate() {
  const client = useQueryClient();

  return useMutation({
    mutationFn: (token: string) =>
      unwrap(api.GET("/api/auth/validate", { params: { query: { token } } })),
    // What /api/participants shows depends on who is asking.
    onSuccess: () =>
      Promise.all([
        client.invalidateQueries({ queryKey: keys.me }),
        client.invalidateQueries({ queryKey: keys.participants }),
      ]),
  });
}

export function useSignOut() {
  const client = useQueryClient();

  return useMutation({
    mutationFn: () => unwrap(api.POST("/api/auth/logout")),
    // Everything cached may have been shaped by the session, so drop it all.
    onSuccess: () => client.resetQueries(),
  });
}

// ---- Users ----

export function useSignUp() {
  return useMutation({
    mutationFn: (user: User) => unwrap(api.POST("/api/users", { body: user })),
  });
}

export function useUpdateUser() {
  const client = useQueryClient();

  return useMutation({
    mutationFn: ({ id, user }: { id: number; user: User }) =>
      unwrap(api.PATCH("/api/users/{user_id}", { params: { path: { user_id: id } }, body: user })),
    onSuccess: () =>
      Promise.all([
        client.invalidateQueries({ queryKey: keys.me }),
        client.invalidateQueries({ queryKey: keys.users }),
      ]),
  });
}

/** Every user. Requires authentication, so only call it from manager pages. */
export function useUsers() {
  return useQuery({
    queryKey: keys.users,
    queryFn: async () => (await unwrap(api.GET("/api/users"))).users ?? [],
  });
}

// ---- Roles ----

/**
 * Role grants. Admins and above get everyone's; anyone else gets only their
 * own, so only call this for everyone from super admin pages.
 */
export function useRoles() {
  return useQuery({
    queryKey: keys.roles,
    queryFn: async () => (await unwrap(api.GET("/api/roles"))).roles ?? [],
  });
}

export function useGrantRole() {
  const client = useQueryClient();

  return useMutation({
    mutationFn: (role: { user_id: number; type: RoleType }) =>
      unwrap(api.POST("/api/roles", { body: role })),
    // The grant may be the caller's own, which changes what the UI offers.
    onSuccess: () =>
      Promise.all([
        client.invalidateQueries({ queryKey: keys.roles }),
        client.invalidateQueries({ queryKey: keys.me }),
      ]),
  });
}

export function useRevokeRole() {
  const client = useQueryClient();

  return useMutation({
    mutationFn: (id: number) =>
      unwrap(api.DELETE("/api/roles/{role_id}", { params: { path: { role_id: id } } })),
    onSuccess: () =>
      Promise.all([
        client.invalidateQueries({ queryKey: keys.roles }),
        client.invalidateQueries({ queryKey: keys.me }),
      ]),
  });
}

// ---- Locations ----

export function useLocations() {
  return useQuery({
    queryKey: keys.locations,
    queryFn: async () => (await unwrap(api.GET("/api/locations"))).locations ?? [],
  });
}

export function useLocation(id: number, enabled = true) {
  return useQuery({
    queryKey: keys.location(id),
    queryFn: () =>
      unwrap(api.GET("/api/locations/{location_id}", { params: { path: { location_id: id } } })),
    enabled,
  });
}

export function useSaveLocation() {
  const client = useQueryClient();

  return useMutation({
    mutationFn: ({ id, location }: { id?: number; location: Location }) =>
      id === undefined
        ? unwrap(api.POST("/api/locations", { body: location }))
        : unwrap(
            api.PATCH("/api/locations/{location_id}", {
              params: { path: { location_id: id } },
              body: location,
            }),
          ),
    onSuccess: () => client.invalidateQueries({ queryKey: keys.locations }),
  });
}

// ---- Opportunities ----

export function useOpportunities() {
  return useQuery({
    queryKey: keys.opportunities,
    queryFn: async () => (await unwrap(api.GET("/api/opportunities"))).opportunities ?? [],
  });
}

export function useOpportunity(id: number, enabled = true) {
  return useQuery({
    queryKey: keys.opportunity(id),
    queryFn: () =>
      unwrap(
        api.GET("/api/opportunities/{opportunity_id}", {
          params: { path: { opportunity_id: id } },
        }),
      ),
    enabled,
  });
}

export function useSaveOpportunity() {
  const client = useQueryClient();

  return useMutation({
    mutationFn: ({ id, opportunity }: { id?: number; opportunity: Opportunity }) =>
      id === undefined
        ? unwrap(api.POST("/api/opportunities", { body: opportunity }))
        : unwrap(
            api.PATCH("/api/opportunities/{opportunity_id}", {
              params: { path: { opportunity_id: id } },
              body: opportunity,
            }),
          ),
    // A capacity change can promote waitlisted participants server-side.
    onSuccess: () =>
      Promise.all([
        client.invalidateQueries({ queryKey: keys.opportunities }),
        client.invalidateQueries({ queryKey: keys.participants }),
      ]),
  });
}

// ---- Participants ----

/**
 * Participation as the API lets the caller see it: `counts` per opportunity
 * for everyone, and `participants` rows that are empty when signed out, the
 * user's own when signed in, and everyone's for a manager.
 *
 * The API has no per-opportunity filter yet, so callers filter client-side
 * (see lib/participants.ts).
 */
export function useParticipants() {
  return useQuery({
    queryKey: keys.participants,
    queryFn: async () => {
      const { counts, participants } = await unwrap(api.GET("/api/participants"));

      return { counts: counts ?? [], participants: participants ?? [] };
    },
  });
}

export function useRegister() {
  const client = useQueryClient();

  return useMutation({
    mutationFn: (body: { user_id: number; opportunity_id: number }) =>
      unwrap(api.POST("/api/participants", { body })),
    onSuccess: () => client.invalidateQueries({ queryKey: keys.participants }),
  });
}

export function useCancelParticipant() {
  const client = useQueryClient();

  return useMutation({
    mutationFn: (id: number) =>
      unwrap(
        api.POST("/api/participants/{participant_id}/cancel", {
          params: { path: { participant_id: id } },
        }),
      ),
    // Cancelling can promote someone off the waitlist, so refetch everyone.
    onSuccess: () => client.invalidateQueries({ queryKey: keys.participants }),
  });
}
