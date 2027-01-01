# Design notes

## Compatibility is a subset question

A change is compatible if everything the producer can now send is still acceptable to a reader that was built earlier. For responses the producer is the server, so the new schema must be a subset of the old one. For requests the producer is an old client, so the old schema must be a subset of the new one.

Writing it down this way has two benefits. Each rule follows from the definition instead of from a list of remembered incidents, and the definition can be tested: generate payloads from one schema and validate them against the other.

**One deliberate exception.** By strict set logic, adding a field to a response is not a subset. DriftGuard calls it safe, because tolerant readers ignore unknown fields and treating every addition as breaking would make the tool unusable. Teams with strict parsers can change that in one line: `[severity]` with `RS102 = "breaking"`.

## Three severities

"Breaking" means some existing client will fail. "Risky" means it depends on how the client was written, such as a new enum value reaching a `switch` without a default. Merging the two would either block harmless releases or hide real risks.

## Missing evidence is not drift

Inference sees examples, not the schema. An empty list says nothing about its elements, and a field that was always `null` says nothing about its type. Such positions are stored as *unknown* and skipped by the diff. Without this rule, every endpoint that happened to return an empty list would raise a false alarm.

## Evidence for renames without storing data

Two payloads recorded from the same resource usually contain the same values. If `user_id` disappears and `id` appears with the same value, that is much stronger evidence than a similar name. Contracts therefore keep up to 24 truncated SHA-256 digests per field. These keep raw values out of the registry, but they are not anonymisation: short values could be guessed. Treat the registry as internal data.

## Alternatives considered

| Choice | Alternative | Why |
|---|---|---|
| SQLite | PostgreSQL | One file, no service to run in CI. All SQL is in `store.py`, so moving is contained. |
| TOML configuration | YAML | The standard library can read it, which keeps the core free of dependencies. |
| `urllib` for probing | `requests`, `httpx` | Probes are sequential and simple. Nothing to install in a bare CI image. |
| Own schema model | Raw JSON Schema | JSON Schema has many spellings of one meaning (`nullable`, type lists, `anyOf` with null). Normalising once keeps the diff simple. |
| Append-only registry | Editable versions | A report from last month can always be reproduced. |
