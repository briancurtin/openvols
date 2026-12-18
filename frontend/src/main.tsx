import { MutationCache, QueryCache, QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { createBrowserRouter, RouterProvider } from "react-router";

import { ApiError, RoleTypes, type RoleType } from "./api/client";
import { keys } from "./api/queries";
import { RequireAuth, RequireRole } from "./auth";
import { Layout } from "./components/Layout";
import { ManageLocations, LocationFormPage } from "./routes/manage/Locations";
import { ManageOpportunities } from "./routes/manage/Opportunities";
import { OpportunityFormPage } from "./routes/manage/OpportunityForm";
import { ManagePeople } from "./routes/manage/People";
import { Opportunities } from "./routes/Opportunities";
import { OpportunityDetail } from "./routes/OpportunityDetail";
import { Profile } from "./routes/Profile";
import { SignIn } from "./routes/SignIn";
import { SignUp } from "./routes/SignUp";
import { Validate } from "./routes/Validate";
import "./styles.css";

/**
 * A 401 anywhere means the session is gone, such as expired or revoked, so
 * refetch who's signed in. That drops the UI to signed out instead of leaving
 * controls that will keep failing; RequireAuth then sends the user to sign in.
 */
function onSessionLost(error: Error, queryKey?: readonly unknown[]) {
  if (error instanceof ApiError && error.status === 401 && queryKey?.[0] !== keys.me[0]) {
    void queryClient.invalidateQueries({ queryKey: keys.me });
  }
}

const queryClient: QueryClient = new QueryClient({
  queryCache: new QueryCache({ onError: (error, query) => onSessionLost(error, query.queryKey) }),
  mutationCache: new MutationCache({ onError: (error) => onSessionLost(error) }),
  defaultOptions: {
    queries: {
      // Retrying a 4xx can't change the answer; only retry server/network trouble.
      retry: (count, error) =>
        count < 2 && !(error instanceof ApiError && error.status < 500),
    },
  },
});

const router = createBrowserRouter([
  {
    element: <Layout />,
    children: [
      { index: true, element: <Opportunities /> },
      { path: "opportunities/:id", element: <OpportunityDetail /> },
      { path: "signin", element: <SignIn /> },
      { path: "signup", element: <SignUp /> },
      { path: "auth/validate", element: <Validate /> },
      {
        path: "profile",
        element: (
          <RequireAuth>
            <Profile />
          </RequireAuth>
        ),
      },
      {
        path: "manage",
        children: [
          { index: true, element: <Manager page={<ManageOpportunities />} /> },
          { path: "opportunities", element: <Manager page={<ManageOpportunities />} /> },
          { path: "opportunities/new", element: <Manager page={<OpportunityFormPage />} /> },
          { path: "opportunities/:id/edit", element: <Manager page={<OpportunityFormPage />} /> },
          // Locations take admin: managers pick from them but can't change them.
          { path: "locations", element: <Admin page={<ManageLocations />} /> },
          { path: "locations/new", element: <Admin page={<LocationFormPage />} /> },
          { path: "locations/:id/edit", element: <Admin page={<LocationFormPage />} /> },
          {
            path: "people",
            element: <Gate minimum={RoleTypes.SUPER_ADMIN} page={<ManagePeople />} />,
          },
        ],
      },
      { path: "*", element: <p>Page not found.</p> },
    ],
  },
]);

function Gate({ minimum, page }: { minimum: RoleType; page: React.ReactNode }) {
  return <RequireRole minimum={minimum}>{page}</RequireRole>;
}

function Manager({ page }: { page: React.ReactNode }) {
  return <Gate minimum={RoleTypes.MANAGER} page={page} />;
}

function Admin({ page }: { page: React.ReactNode }) {
  return <Gate minimum={RoleTypes.ADMIN} page={page} />;
}

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <QueryClientProvider client={queryClient}>
      <RouterProvider router={router} />
    </QueryClientProvider>
  </StrictMode>,
);
