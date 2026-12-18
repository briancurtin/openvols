import { useState, type FormEvent } from "react";
import { Link, useSearchParams } from "react-router";

import { useRequestSignIn } from "../api/queries";
import { ErrorMessage, TextField } from "../components/forms";

export function SignIn() {
  const [email, setEmail] = useState("");
  const [params] = useSearchParams();
  const next = params.get("next") ?? "/";
  const request = useRequestSignIn();

  function submit(event: FormEvent) {
    event.preventDefault();
    request.mutate(email);
  }

  if (request.isSuccess) {
    return <CheckEmail email={email} next={next} />;
  }

  return (
    <section className="narrow">
      <h1>Sign in</h1>
      <p className="muted">We'll email you a link. No password needed.</p>
      <form onSubmit={submit} className="form">
        <TextField
          label="Email"
          name="email"
          type="email"
          required
          autoFocus
          value={email}
          onChange={(e) => setEmail(e.target.value)}
        />
        <ErrorMessage error={request.error} />
        <button type="submit" disabled={request.isPending}>
          Email me a sign-in link
        </button>
      </form>
      <p>
        New here? <Link to={`/signup?next=${encodeURIComponent(next)}`}>Create an account</Link>
      </p>
    </section>
  );
}

export function CheckEmail({ email, next }: { email: string; next: string }) {
  // INTERIM: POST /api/auth/login doesn't send email yet, and the validate
  // token is the email address itself. Remove the dev link when
  // https://github.com/briancurtin/openvols/issues/57 lands.
  const devLink = `/auth/validate?token=${encodeURIComponent(email)}&next=${encodeURIComponent(next)}`;

  return (
    <section className="narrow">
      <h1>Check your email</h1>
      <p>
        We sent a sign-in link to <strong>{email}</strong>.
      </p>
      {import.meta.env.DEV && (
        <p className="panel muted">
          Development: magic links aren't sent yet. <Link to={devLink}>Continue as {email}</Link>
        </p>
      )}
    </section>
  );
}
