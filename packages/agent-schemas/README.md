# @insani/agent-schemas

JSON Schema files generated from the Pydantic schemas in
`apps/api/insani_api/schemas/agent_io.py`.

These schemas are the contract between the LLM and the system.
`apps/web` consumes the TypeScript types generated from them.

A generator script (`scripts/generate_schemas.py`) will materialise:

- `packages/agent-schemas/schemas/*.json` — JSON Schemas
- `packages/shared-types/src/agent-io.ts` — TypeScript types

Phase 1 ships the Pydantic source of truth; the generator and consumer
land with Phase 1 acceptance.
