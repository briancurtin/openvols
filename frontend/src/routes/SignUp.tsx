import { Link, useSearchParams } from "react-router";

import { useRequestSignIn, useSignUp } from "../api/queries";
import { emptyUser, UserForm } from "../components/UserForm";
import { CheckEmail } from "./SignIn";

export function SignUp() {
  const [params] = useSearchParams();
  const next = params.get("next") ?? "/";
  const signUp = useSignUp();
  const requestSignIn = useRequestSignIn();

  if (signUp.isSuccess) {
    return <CheckEmail email={signUp.data.email} next={next} />;
  }

  return (
    <section className="narrow">
      <h1>Create an account</h1>
      <UserForm
        initial={emptyUser}
        submitLabel="Create account"
        pending={signUp.isPending}
        error={signUp.error}
        // A new account signs in the same way as everyone else: by email link,
        // which also validates the address.
        onSubmit={(user) =>
          signUp.mutate(user, { onSuccess: (created) => requestSignIn.mutate(created.email) })
        }
      />
      <p>
        Already have an account? <Link to={`/signin?next=${encodeURIComponent(next)}`}>Sign in</Link>
      </p>
    </section>
  );
}
