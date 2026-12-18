import { useState, type FormEvent } from "react";
import { Link, useNavigate, useParams } from "react-router";

import type { Location } from "../../api/client";
import { useLocation, useLocations, useSaveLocation } from "../../api/queries";
import { ErrorMessage, fieldErrors, TextField } from "../../components/forms";
import { ManageTabs } from "./ManageTabs";

const FIELDS = ["name", "address", "city", "state", "postal_code", "country"];

export function ManageLocations() {
  const locations = useLocations();

  return (
    <section>
      <ManageTabs />
      <div className="toolbar">
        <h1>Locations</h1>
        <Link className="button" to="/manage/locations/new">
          New location
        </Link>
      </div>
      {locations.isPending && <p className="muted">Loading…</p>}
      <ErrorMessage error={locations.error} />
      {locations.data && (
        <table>
          <thead>
            <tr>
              <th>Name</th>
              <th>Address</th>
            </tr>
          </thead>
          <tbody>
            {locations.data.map((l) => (
              <tr key={l.id}>
                <td>
                  <Link to={`/manage/locations/${l.id}/edit`}>{l.name}</Link>
                </td>
                <td>
                  {l.address}, {l.city}, {l.state} {l.postal_code}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </section>
  );
}

/** Create (no :id) or edit (with :id) a location. */
export function LocationFormPage() {
  const params = useParams();
  const id = params.id === undefined ? undefined : Number(params.id);
  const existing = useLocation(id ?? 0, id !== undefined);

  if (id !== undefined && existing.isPending) {
    return <p className="muted">Loading…</p>;
  }

  if (existing.isError) {
    return <ErrorMessage error={existing.error} />;
  }

  const initial: Location = existing.data
    ? {
        name: existing.data.name,
        address: existing.data.address,
        city: existing.data.city,
        state: existing.data.state,
        postal_code: existing.data.postal_code,
        country: existing.data.country,
      }
    : { name: "", address: "", city: "", state: "", postal_code: "", country: "US" };

  return (
    <section>
      <ManageTabs />
      <h1>{id === undefined ? "New location" : "Edit location"}</h1>
      <LocationForm id={id} initial={initial} />
    </section>
  );
}

function LocationForm({ id, initial }: { id?: number; initial: Location }) {
  const [form, setForm] = useState<Location>(initial);
  const save = useSaveLocation();
  const navigate = useNavigate();
  const errors = fieldErrors(save.error);

  function set(key: keyof Location, value: string) {
    setForm({ ...form, [key]: value });
  }

  function submit(event: FormEvent) {
    event.preventDefault();
    save.mutate({ id, location: form }, { onSuccess: () => navigate("/manage/locations") });
  }

  return (
    <form onSubmit={submit} className="form narrow">
      <TextField
        label="Name"
        name="name"
        required
        minLength={4}
        value={form.name}
        onChange={(e) => set("name", e.target.value)}
        error={errors.name}
      />
      <TextField
        label="Street address"
        name="address"
        required
        minLength={9}
        value={form.address}
        onChange={(e) => set("address", e.target.value)}
        error={errors.address}
      />
      <div className="row">
        <TextField
          label="City"
          name="city"
          required
          minLength={3}
          value={form.city}
          onChange={(e) => set("city", e.target.value)}
          error={errors.city}
        />
        <TextField
          label="State"
          name="state"
          required
          minLength={2}
          maxLength={2}
          value={form.state}
          onChange={(e) => set("state", e.target.value.toUpperCase())}
          error={errors.state}
        />
        <TextField
          label="ZIP"
          name="postal_code"
          required
          inputMode="numeric"
          minLength={5}
          maxLength={5}
          value={form.postal_code}
          onChange={(e) => set("postal_code", e.target.value)}
          error={errors.postal_code}
        />
      </div>
      <ErrorMessage error={save.error} fields={FIELDS} />
      <div className="toolbar">
        <button type="submit" disabled={save.isPending}>
          {save.isPending ? "Saving…" : "Save"}
        </button>
        <Link to="/manage/locations">Cancel</Link>
      </div>
    </form>
  );
}
