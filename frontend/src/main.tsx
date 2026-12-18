import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { createBrowserRouter, RouterProvider } from "react-router";

import { ApiError } from "./api/client";
import { RequireAuth, RequireManager } from "./auth";
import { Layout } from "./components/Layout";
import { ManageLocations, LocationFormPage } from "./routes/manage/Locations";
import { ManageOpportunities } from "./routes/manage/Opportunities";
import { OpportunityFormPage } from "./routes/manage/OpportunityForm";
import { Opportunities } from "./routes/Opportunities";
import { OpportunityDetail } from "./routes/OpportunityDetail";
import { Profile } from "./routes/Profile";
import { SignIn } from "./routes/SignIn";
import { SignUp } from "./routes/SignUp";
import { Validate } from "./routes/Validate";
import "./styles.css";

const queryClient = new QueryClient({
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
          { path: "locations", element: <Manager page={<ManageLocations />} /> },
          { path: "locations/new", element: <Manager page={<LocationFormPage />} /> },
          { path: "locations/:id/edit", element: <Manager page={<LocationFormPage />} /> },
        ],
      },
      { path: "*", element: <p>Page not found.</p> },
    ],
  },
]);

function Manager({ page }: { page: React.ReactNode }) {
  return <RequireManager>{page}</RequireManager>;
}

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <QueryClientProvider client={queryClient}>
      <RouterProvider router={router} />
    </QueryClientProvider>
  </StrictMode>,
);
