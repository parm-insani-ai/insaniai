# Seed data

Realistic **fictional** developments and companies used when the system
runs with mock adapters. Every entry has a `MOCK —` prefix on the name
so the UI can label it clearly.

Loaded by `scripts/seed.py` (coming next commit) against a local
Postgres. Do not commit real company names here — real data comes from
live adapters once credentials are available.

Current seed sources:

- `apps/api/insani_api/adapters/discovery/mock_hrm.py` — 5 developments
- `apps/api/insani_api/adapters/discovery/mock_businesses.py` — 5
  companies

The seed script simply invokes these adapters and writes rows. This
guarantees that whatever the mock agents see at runtime matches what the
operator sees on the dashboard after seeding.
