# OpenVols Technical Design

## Overview

The OpenVols system is an open source volunteer management platform that focuses on providing limited friction to prospective volunteers that want to participate in opportunities to serve their community.

## Scope

### MVP
* Opportunities are listed and able to auto-approve registrations and waitlist participants
  * Waitlisted participants are auto-approved FIFO as opportunity capacity opens
* Users can authenticate via email magic link and set their contact information and preferences
* Users with access to a role can assume elevated privileges, such as managing an Organization
* Users can register to participate in an opportunity, or cancel their participation
* Email notifications can be sent 48 hours in advance of the opportunity

### Likely followup scope

* Registration and waitlist approval configurations, manual vs. automatic
* SMS notifications

## System architecture

At a high level, the system includes:
Pesentation tier:
* Browser-based UI

Application tier:
* REST API service that integrates with a database and backs the UI
* Notification service that sends email and SMS reminders

Data tier:
* Relational database, e.g., Postgres

```mermaid
C4Context
    title System Context diagram for OpenVols
    Boundary(outer_boundary, "") {
      Person(user_existing, "Existing User", "A registered user")
      Person(user_new, "User")
      System(frontend, "Browser UI", "React App")

      Boundary(deployment, "OpenVols deployment") {
        System(api, "REST API", "FastAPI service")
        System(notifications, "Notifications", "Email & SMS")
        System(otel_collector, "OTel Collector", "Metrics & Traces")
      }
    }
    Boundary(hosted_saas_providers, "SaaS Providers", "Vendors TBD, abstracted in OV") {
      SystemDb_Ext(hosted_database, "Postgres")
      SystemDb_Ext(hosted_observability, "Observability")
      System_Ext(hosted_email, "Email provider")
      System_Ext(hosted_sms, "SMS provider")
    }

    BiRel(user_existing, frontend, "")
    BiRel(user_new, frontend, "")
    BiRel(frontend, api, "REST APIs")

    Rel(api, hosted_email, "", "Sends immediate emails")
    BiRel(api, hosted_database, "Platform state")
    Rel(api, otel_collector, "o11y data")

    BiRel(notifications, hosted_database, "Platform state")
    Rel(notifications, hosted_email, "", "Sends scheduled emails")
    Rel(notifications, hosted_sms, "Sends SMS")
    Rel(notifications, otel_collector, "o11y data")

    Rel(otel_collector, hosted_observability, "Observability")

    UpdateElementStyle(otel_collector, $fontColor="black", $bgColor="grey")
    UpdateLayoutConfig($c4ShapeInRow="3", $c4BoundaryInRow="1")
```

### UI

The UI lives in `frontend/`: a React + TypeScript single-page app built with Vite. See [its README](../../frontend/README.md).

* It speaks to the REST API only via same-origin `/api` requests. In development Vite proxies `/api` to uvicorn, so the `HttpOnly` session cookie works with no CORS configuration.
* Request and response types are generated from [the OpenAPI spec](../openapi.json) with `openapi-typescript`, so backend model changes surface as frontend compile errors.
* Server state is managed with TanStack Query, with all queries and mutations in one module so cache invalidation can't be forgotten by a page.
* No business logic: approval and waitlist decisions are the registration engine's, and validation messages come from the API's 422 responses.

### REST API

The REST API will be served by [FastAPI](https://fastapi.tiangolo.com/).

A few high level ideas:
* Authentication will be passwordless via "magic link" emails, or API keys.
* Authorization is controlled via roles that authenticated users can assume.
* Strict separation between REST layer and business logic. No code in the REST layer that isn't about HTTP.
* Use [Pydantic](https://pydantic.dev/docs/validation/latest/get-started/) models
* Use [OpenTelemetry](https://opentelemetry.io/docs/languages/python/) for metrics and tracing.
  * Use [structlog](https://www.structlog.org/en/stable/index.html) with [the OTel SDK](https://www.structlog.org/en/stable/frameworks.html#opentelemetry) to correlate logs with traces.

Most APIs here are CRUD operations without much or any logic. Add a location, update a title, etc. One operations requires more logic: registration and the waitlist.

#### Registration engine

The main feature of this platform is transitioning interested volunteer users to registered participants. This will happen inside the core of the REST API.

See [Registration.tla](../../specs/Registration.tla) and [Waitlist.tla](../../specs/Waitlist.tla) for TLA+ specifications of how the registration system is designed.

> A quick aside about the _why_...
>
> The likelihood of multiple concurrent registrations and approvals, especially conflicting ones, is infinitesimally small for this platform. At the same time, the stakes of getting things wrong, such as allowing an extra participant, are pretty low in my experience.
>
> Keeping things simple and accepting those outcomes are normally a pretty good tradeoff in a business sense for something as low risk as this. Managing complexity is the name of the game, and adding to it unneccessarily can bring a lot of pain. At the same time, I'm unemployed as I'm writing this, I want to replace a similar system I built as a one-off (https://frtrails.org), and I want to learn a few things with this project. Making this more robust than it needs to be is a tradeoff that'll benefit myself and the users at some point. Plus, it's a fun side-project after all :)

In plain English, we'll be using one database table and identifying users as **approved** or **waitlisted** in code based on their `approved` value. It's roughly how any other waitlist works—just being explicit up front to ensure people and tools are on the same page.
* When a user registers their participation and `capacity > 0`, they are `approved = true`
* When a user registers their participation and `capacity == 0`, they are `approved = false`, aka waitlisted.
* When the capacity of the opportunity rises above the count of `approved = true` participants, participants can be added if the count is less or equal to the new open capacity. This may happen due to a user canceling their participation, or by updating the event's capacity. Both must trigger evaluation of the wait list.
* It must be impossible to have `capacity < 0`

### Notifications

The notification system is a periodic service that finds scheduled notifications to be sent to participants, such as email reminders for an upcoming opportunity. The service doesn't need to be running at all times because reminders don't need to be sent at all times, so a `cron` inspired design is sufficient. This way deployment can happen via something like [AWS EventBridge + Lambda](https://docs.aws.amazon.com/lambda/latest/dg/with-eventbridge-scheduler.html), or our likely choice of Fly.io [Cron Manager](https://fly.io/docs/blueprints/task-scheduling/).

## Data model

See [openvols.models](../../src/openvols/models.py) for Pydantic-based models.

### Type boundaries

The application tier, built in Python and consisting of the REST API and Notification systems, communicates bidirectionally with the presentation and data tiers, via layers in the system.

#### Between Python and JSON

The API layer speaks JSON to and from the UI, and does so neatly via the Pydantic models used throughout the application tier. Nearly all strings are defined as `Field(min_length=n)`, which don't support incoming `null`. If the UI or direct API access sends `null`, those will be rejected during validation in the API layer.

Currently only `phone` fields will accept `null` as an input because it has a default `None`. All other `str` fields in models need to be either omitted or given `""` in the JSON input when constructing the model.

#### Between Python and Postgres

The data layer handles all Postgres related functionality—connection pool, transactions, and queries, along with serialization and deserialization between Postgres and Python types. A lot of this is handled automatically by `asyncpg`'s [type conversion](https://magicstack.github.io/asyncpg/current/usage.html#type-conversion).

What that conversion does is a 1:1 mapping to the column type, which is not always what we want. In order to hold invariants within the Python code, we need a few translations.

| From Python | To Postgres column | Back to Python |
|-------------|--------------------|----------------|
| `"hi"`      | `TEXT NOT NULL`    | `"hi"`         |
| `"hey"`     | `TEXT` (nullable)  | `"hey"`        |
| `""`        | `TEXT` (nullable)  | `""`           |

We don't want `None` coming back from nullable columns, except in one case: Phone Numbers. In data model there are places we use a Pydantic type called `USPhoneNumbers` that is optionally `None`. Except for that case, strings should roundtrip through the data tier.

A little about why: Storage-wise, a nullable column takes 1 bit of the already allocated null bitmap on a row, so it's basically free (to a point). Storing `""` is at least 1 byte. There are also impacts from the query analyzer in how it handles these columns when they're used in conditionals.

## REST API

### Versioning

API versioning is handled through the `X-OpenVols-API-Version` header, which defaults to the latest if not set. The versioning scheme is date-based, using `YYYY-MM-DD` format, such as `2026-08-17`.

### Spec

See [OpenAPI Spec](../openapi.json) for the full specification. This is available from a running instance at the `/docs` route.

### Authentication and authorizatio

Most APIs in this service have some authentication needs, save for some `GET`s and a few `POST`s. All authenticated APIs need some authorization role, with the default role being the lowest access, `user`.

Unauthenticated:
  - POST /api/auth/login
  - GET /api/auth/validate
  - POST /api/auth/logout
    - Clears the session cookie, and deletes the session row when the cookie
      matches one. Not behind a session requirement, since an already-expired
      or already-deleted session still needs to be able to shed its cookie.
  - GET /api/locations
  - GET /api/locations/{location_id}
  - GET /api/opportunities
  - GET /api/opportunities/{opportunity_id}
  - GET /api/participants
    - Unauthenticated response includes only `counts`, the approved and
      waitlisted participants per opportunity, with no participant rows. A
      cookie whose session has expired is treated as anonymous here.

Authenticated:
  - GET /api/auth/me
    - Role: user
    - The caller's user, plus `role`, the role this request acts with (see [Roles](#roles))
  - GET /api/users
    - Role: manager
  - GET /api/users/{user_id}
    - Role: manager
  - PATCH /api/users/{user_id}
    - Role: user for their own, admin for anyone's
  - DELETE /api/users/{user_id}
    - Role: user for their own, admin for anyone's
  - GET /api/roles
    - Role: user sees only their own roles, admin sees all
  - POST /api/roles
    - Role: super_admin
  - GET /api/roles/{role_id}
    - Role: user for their own (anyone else's is a 404), admin for anyone's
  - PATCH /api/roles/{role_id}
    - Role: super_admin
  - DELETE /api/roles/{role_id}
    - Role: super_admin
    - Takes effect on the user's sessions and API keys at their next request
  - POST /api/locations
    - Role: admin
  - PATCH /api/locations/{location_id}
    - Role: admin
  - DELETE /api/locations/{location_id}
    - Role: admin
    - Not currently implemented
  - GET /api/agreements
    - Role: manager
  - POST /api/agreements
    - Role: admin
  - GET /api/agreements/{agreement_id}
    - Role: user
  - PATCH /api/agreements/{agreement_id}
    - Role: admin
  - DELETE /api/agreements/{agreement_id}
    - Role: admin
    - Not currently implemented
  - POST /api/opportunities
    - Role: manager
  - PATCH /api/opportunities/{opportunity_id}
    - Role: manager
  - DELETE /api/opportunities/{opportunity_id}
    - Role: manager
    - Not currently implemented
  - GET /api/participants
    - Role: user sees `counts` plus their own participant rows
    - Role: manager sees `counts` plus every participant row
  - GET /api/participants/{participant_id}
    - Role: manager
  - POST /api/participants
    - Role: user registering themselves, manager registering anyone
  - PATCH /api/participants/{participant_id}
    - Role: manager
    - Not user: the body carries `approved`, which would let a user skip the
      waitlist. Users change their participation through `/cancel`.
  - DELETE /api/participants/{participant_id}
    - Role: user
    - Not currently implemented: deleting an approved participant has to
      promote the next waitlisted one
  - POST /api/participants/{participant_id}/cancel
    - Role: user for their own registration, manager for anyone's
  - POST /api/api-keys
    - Role: admin, cookie session only
  - GET /api/api-keys
    - Role: admin, cookie session only
    - Lists every user's keys, never the key itself
  - DELETE /api/api-keys/{api_key_id}
    - Role: admin, cookie session only
  - POST /api/api-keys/{api_key_id}/rotate
    - Role: admin, cookie session only
    - Moves the old key's expiry to the given time (never later) and returns a new key
  - POST /api/participants/{participant_id}/approve
    - Role: manager
    - Not currently implemented, see https://github.com/briancurtin/openvols/issues/67

#### Roles

A request acts with one effective role: a cookie session with its user's highest granted role, and an API key with the lesser of its own role and its user's (see [API keys](#api-keys)). Roles are ordered, `user < manager < admin < super_admin`, and each includes the ones below it. A request with no valid credentials gets a 401. A request whose role is too low gets a 403, so a client can tell "sign in" apart from "not allowed".

Only a super admin can grant roles, so the first one comes from outside the API: set `OPENVOLS_API_BOOTSTRAP_ADMIN_EMAIL`, and at startup that user is created if needed and made a super admin. This is idempotent, and it works with the in-memory store, which a CLI couldn't reach. A new user gets placeholder names to change on their profile.

#### Cookie sessions

Authenticated requests carry a session in the `ov_session` cookie, set by `GET /api/auth/validate`. Sessions are server-side rows in Postgres: the cookie holds an opaque random token, and the database stores only its SHA-256 hash, so a database leak hands out no live sessions. A session
lives for 14 days from issuance.

The cookie is `HttpOnly` (never readable from JS -- credential handling stays out of the frontend's hands), `SameSite=Lax` (a magic-link click is a top-level GET navigation from an email client, and the session has to survive it -- `Strict` would not), and `Secure` by default. Local development over plain http can relax the last flag with `OPENVOLS_API_COOKIE_SECURE=false`.

#### API keys

Any of the routes that support cookie auth can also support API key auth. This will likely be used
to support migrations from other platforms, along with the OpenVols hosted instance providing
API keys to deployed instance users that want to take advantage of opportunity mirroring.

A key is sent as `Authorization: ApiKey <key>`. When that header is present it is the credential: a malformed or invalid one gets a 401 even alongside a valid cookie, so a broken key is never masked by a session. Keys look like `ov_...` so secret scanners and people can recognize a leaked one.

Like sessions, keys are 256 bits of CSPRNG output and Postgres stores only their SHA-256 hash, along with an 8 character `prefix` so a UI can tell keys apart. The plaintext is returned once, from `POST /api/api-keys` or `POST /api/api-keys/{api_key_id}/rotate`, and never again. Every key has a required `expires`, which must be in the future and no more than 365 days out.

Every key also has a `role`, the most it can do, which defaults to `user`. A key can be scoped below its user's highest role but never above it; asking for more is a 403. The role is checked again on every use: a key acts with the lesser of its own role and its user's current highest role, so taking a role away from a user takes it away from their keys too.

Keys are created, listed, rotated, and revoked via `/api/api-keys`, which only accepts a cookie session: a leaked key can't mint successors that outlive its own expiry.

Rotating a key issues a successor with the same name, role, and original expiry, and moves the old key's expiry to a caller-chosen time: a window for clients to switch over, or now to cut a leaked key off at once. The old key's expiry can only move earlier, so repeated rotation can't keep a key alive past the 365 day limit.

## Notifications

Notifications for OpenVols are primarily handled through email, with optional reminders sent via SMS for participants of upcoming opportunities.

### Email

#### Magic link flow with a JWT
This API should serve a dual purpose of causing email to be sent from one of two different email templates based on context. From an explicit sign-in context, the email should be about signing in. From an email validation context, such as a user registering for the first time for an opportunity, the email should be about validating their email address. In both cases, the API returns an auth cookie to log the user in.

#### Opportunity registration confirmation, including waitlisted users

Users should receive an email after signing up for an opportunity, with conditional wording depending on whether or not they are approved. The email should include the details of the opporunity, along with a calendar invite in ICS format as an attachment of type `text/calendar` for email clients to render.

#### Opportunity waitlist promotion

When a user gets switched from `approved=false` to `approved=true` through any of the update, cancel, approve APIs, they should get an email notifying that they are now off the waitlist and fully registered.

#### Opportunity reminder

A reminder of an upcoming opportunity should be sent to all approved registrants. This will be scheduled by the notification service to be sent 48 hours in advance.

#### Opportunity cancellation

### SMS

#### Opportunity reminder
A reminder of an upcoming opportunity should be sent to all approved registrants that have provided a phone number and opted in to receiving SMS notifications. This will be scheduled by the notification service to be sent 48 hours in advance.

## Observability

OpenTelemetry, or OTel, will be used to observe the systems within OpenVols. All routes should use OTel to track metrics and traces, to be collected by an OTel Collector, and ingested by some metrics service. For the platform, no specific metrics service is defined, so deployers can choose.

Deployments will then decide how to ingest the metrics, such as tracking SLOs.

## Testing

The backend systems should be sufficiently tested using `pytest` and any helpful fixtures to enable unit and integration testing. FastAPI, for example, provides its own fixtures that enable easier testing of the HTTP layer. Testing in the data layer of the Postgres integration will require some running Postgres instance, likely via Docker Compose. TBD.

Front testing: TBD
