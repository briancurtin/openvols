import { RoleTypes, type RoleType, type StoredRole } from "../../api/client";
import { useGrantRole, useMe, useRevokeRole, useRoles, useUsers } from "../../api/queries";
import { ErrorMessage } from "../../components/forms";
import { ManageTabs } from "./ManageTabs";

const ROLE_NAMES: Record<RoleType, string> = {
  [RoleTypes.USER]: "User",
  [RoleTypes.MANAGER]: "Manager",
  [RoleTypes.ADMIN]: "Admin",
  [RoleTypes.SUPER_ADMIN]: "Super admin",
};

// Everyone already has USER without a grant, so it's never offered.
const GRANTABLE = [RoleTypes.MANAGER, RoleTypes.ADMIN, RoleTypes.SUPER_ADMIN] as const;

/** Grant and revoke roles. Super admins only, as the API requires. */
export function ManagePeople() {
  const users = useUsers();
  const roles = useRoles();
  const me = useMe();
  const grant = useGrantRole();
  const revoke = useRevokeRole();

  const rolesFor = (userId: number): StoredRole[] =>
    (roles.data ?? [])
      .filter((r) => r.user_id === userId)
      .sort((a, b) => a.type - b.type);

  return (
    <section>
      <ManageTabs />
      <h1>People</h1>
      <p className="muted">
        Roles include everything below them: managers run opportunities, admins also manage
        locations and API keys, and super admins also grant roles.
      </p>
      {(users.isPending || roles.isPending) && <p className="muted">Loading…</p>}
      <ErrorMessage error={users.error ?? roles.error} />
      <ErrorMessage error={grant.error ?? revoke.error} />
      {users.data && roles.data && (
        <table>
          <thead>
            <tr>
              <th>Name</th>
              <th>Email</th>
              <th>Roles</th>
              <th>Grant</th>
            </tr>
          </thead>
          <tbody>
            {[...users.data]
              .sort((a, b) => a.last_name.localeCompare(b.last_name))
              .map((u) => {
                const granted = rolesFor(u.id);
                const offered = GRANTABLE.filter((type) => !granted.some((r) => r.type === type));

                return (
                  <tr key={u.id}>
                    <td>
                      {u.first_name} {u.last_name}
                    </td>
                    <td>{u.email}</td>
                    <td>
                      {granted.length === 0 && <span className="muted">User</span>}
                      {granted.map((r) => (
                        <RoleChip
                          key={r.id}
                          role={r}
                          // Revoking your own super admin role could leave nobody
                          // able to grant roles; another super admin has to do it.
                          locked={u.id === me.data?.id && r.type === RoleTypes.SUPER_ADMIN}
                          disabled={revoke.isPending}
                          onRevoke={() => revoke.mutate(r.id)}
                        />
                      ))}
                    </td>
                    <td>
                      {offered.length > 0 && (
                        <select
                          aria-label={`Grant a role to ${u.first_name} ${u.last_name}`}
                          value=""
                          disabled={grant.isPending}
                          onChange={(e) =>
                            grant.mutate({
                              user_id: u.id,
                              type: Number(e.target.value) as RoleType,
                            })
                          }
                        >
                          <option value="" disabled>
                            Grant…
                          </option>
                          {offered.map((type) => (
                            <option key={type} value={type}>
                              {ROLE_NAMES[type]}
                            </option>
                          ))}
                        </select>
                      )}
                    </td>
                  </tr>
                );
              })}
          </tbody>
        </table>
      )}
    </section>
  );
}

function RoleChip({
  role,
  locked,
  disabled,
  onRevoke,
}: {
  role: StoredRole;
  locked: boolean;
  disabled: boolean;
  onRevoke: () => void;
}) {
  return (
    <span className="badge open">
      {ROLE_NAMES[role.type]}{" "}
      {!locked && (
        <button
          className="link"
          disabled={disabled}
          aria-label={`Revoke ${ROLE_NAMES[role.type]}`}
          onClick={onRevoke}
        >
          ×
        </button>
      )}
    </span>
  );
}
