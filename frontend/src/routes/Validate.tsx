import { useEffect, useRef } from "react";
import { Link, useNavigate, useSearchParams } from "react-router";

import { useValidate } from "../api/queries";
import { ErrorMessage } from "../components/forms";

/** The landing page for a magic link: trade the token for a session cookie. */
export function Validate() {
  const [params] = useSearchParams();
  const token = params.get("token") ?? "";
  // Only same-site paths, so a crafted link can't bounce users elsewhere.
  const rawNext = params.get("next") ?? "/";
  const next = rawNext.startsWith("/") && !rawNext.startsWith("//") ? rawNext : "/";
  const validate = useValidate();
  const navigate = useNavigate();
  const sent = useRef(false);

  useEffect(() => {
    // Development StrictMode runs effects twice; a token is spent once.
    if (sent.current || !token) {
      return;
    }

    sent.current = true;
    validate.mutate(token, { onSuccess: () => navigate(next, { replace: true }) });
  }, [token, next, validate, navigate]);

  if (!token) {
    return <p className="error">This sign-in link is missing its token.</p>;
  }

  if (validate.isError) {
    return (
      <section className="narrow">
        <h1>That link didn't work</h1>
        <ErrorMessage error={validate.error} />
        <p>
          <Link to="/signin">Request a new link</Link>
        </p>
      </section>
    );
  }

  return <p className="muted">Signing you in…</p>;
}
