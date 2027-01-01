# DriftGuard

[![CI](https://github.com/RatneshwarPandey12220865/driftguard/actions/workflows/ci.yml/badge.svg)](https://github.com/RatneshwarPandey12220865/driftguard/actions/workflows/ci.yml) [![Docker image](https://github.com/RatneshwarPandey12220865/driftguard/actions/workflows/docker.yml/badge.svg)](https://github.com/RatneshwarPandey12220865/driftguard/actions/workflows/docker.yml)

**Detects breaking changes in an HTTP API before its consumers do.**

A backend developer renames `user_id` to `id` and drops `email`. Every backend test still passes, and the mobile app crashes the next morning. DriftGuard records what an API really returns, compares every new version with that record, and fails the build when a change would break somebody, naming who.

![DriftGuard report: 8 breaking changes, 2 of 3 consumers would stop working](docs/images/report.png)

See the full [sample report](docs/sample-report/drift-report.html) (download and open it) or its [pull-request version](docs/sample-report/drift-report.md).

**Built with:** Python standard library for the core, FastAPI and Uvicorn for the optional server, SQLite, pytest, Docker, GitHub Actions.

## Try it

You need Python 3.11 or newer. No database, account or API key is required.

```bash
git clone https://github.com/RatneshwarPandey12220865/driftguard.git
cd driftguard
pip install -e ".[dev]"
python demo/run_demo.py
```

Then open `demo/output/v2/drift-report.html` in a browser. To skip the installation, [use the Docker image](#run-it-with-docker).

The demo starts a real shop API three times. It records v1, passes v1.1 (which only adds fields) and stops v2, a "harmless cleanup" that breaks the mobile app and the billing worker.

You can also compare any two JSON payloads or OpenAPI files:

```console
$ driftguard diff yesterday.json today.json
  x RS101 GET /payload [response 200] $.email
      'email' was removed
  x RS103 GET /payload [response 200] $.user_id
      'user_id' looks renamed to 'id'

2 breaking, 0 risky, 0 safe, 0 waived. Suggested bump: major.
RESULT: FAIL
```

## What makes it different from a JSON diff

**It knows which direction the data flows.** The same edit can be safe or breaking depending on who sends the payload:

| Edit | In a response | In a request |
|---|---|---|
| optional field becomes required | safe | **breaking** |
| required field becomes optional | **breaking** | safe |
| `integer` widens to `number` | **breaking** | safe |
| enum gains a value | risky | safe |
| enum loses a value | safe | **breaking** |

**It recognises renames.** A removed and an added field are paired using their type, their name and hashed evidence of the values seen, so the report says "renamed" instead of leaving you to work it out.

**It knows who is affected.** Each consumer lists the fields it uses. The gate can fail on any breaking change, or only on those that reach a registered consumer.

**Exceptions expire.** A waiver needs a reason and an end date. After that date the build fails again.

## How it works

```mermaid
flowchart LR
    live[Running service] -->|probe| infer[Infer schema<br>from many samples]
    spec[OpenAPI file] --> import[Import]
    infer --> model[Contract model]
    import --> model
    model --> registry[(Versioned registry<br>SQLite)]
    registry --> diff[Direction-aware diff<br>33 rules]
    model --> diff
    diff --> policy[Consumers, waivers,<br>gate]
    policy --> out[HTML, Markdown, JSON<br>and an exit code]
```

| Module | Responsibility |
|---|---|
| [`diff.py`](src/driftguard/diff.py) | The compatibility engine |
| [`rules.py`](src/driftguard/rules.py) | The rule catalogue, with stable IDs and explanations |
| [`renames.py`](src/driftguard/renames.py) | Rename detection |
| [`infer.py`](src/driftguard/infer.py), [`openapi.py`](src/driftguard/openapi.py) | The two sources of contracts |
| [`policy.py`](src/driftguard/policy.py) | Consumer impact, waivers, gate, version advice |
| [`store.py`](src/driftguard/store.py), [`server.py`](src/driftguard/server.py) | Registry, HTTP API and dashboard |

The reasoning behind the main choices is in [docs/design.md](docs/design.md).

## Project layout

```text
src/driftguard/    the tool itself
demo/              a shop API whose v2 breaks its clients
tests/             unit, integration and end-to-end tests
docs/              design decisions and a sample report
.github/workflows/ tests on Linux and Windows, and the Docker image
```

## How it is tested

116 tests, 96% branch-aware coverage. The most valuable ones are the [property tests](tests/unit/test_diff_properties.py). They generate 400 random schemas with random edits and check the engine against an independent validator:

- if the engine calls a change safe, no generated payload may break the other side;
- if a generated payload does break the other side, the engine must have reported something.

They earned their keep. Seed 39 showed that when a request field widened from `integer` to `number` *and* gained a stricter minimum, the minimum was ignored and the change was called safe. The fix and its regression test are in [`test_diff.py`](tests/unit/test_diff.py).

```bash
pytest                    # everything
pytest -m "not e2e"       # without the tests that start servers
```

## Using it in CI

```yaml
- run: driftguard check -c driftguard.toml   # exit 1 on a breaking change, 2 if it could not run
- run: cat .driftguard/reports/drift-report.md >> "$GITHUB_STEP_SUMMARY"
  if: always()
```

A complete, commented configuration is in [demo/driftguard.toml](demo/driftguard.toml).

| Command | Purpose |
|---|---|
| `driftguard record` | Probe the service and store a contract version |
| `driftguard check` | Probe the service and compare it with the registry |
| `driftguard diff OLD NEW` | Compare two files |
| `driftguard verify CONTRACT PAYLOAD` | Validate one payload against a contract |
| `driftguard history` / `export` / `rules` | Inspect the registry and the rules |
| `driftguard serve` | Registry API and dashboard (needs the `server` extra) |

## Run it with Docker

```bash
docker run --rm -p 8080:8080 -v driftguard-data:/data ghcr.io/ratneshwarpandey12220865/driftguard
```

This starts the contract registry on http://localhost:8080. Published contracts are kept in the `driftguard-data` volume.

The image is built, tested and published by [GitHub Actions](.github/workflows/docker.yml). To build it yourself, run `docker build -t driftguard .`

## Limits

- A recorded contract is only as good as its probes. A field that never appears in a sample is invisible, so list several IDs per endpoint or import the OpenAPI file.
- `anyOf` between different object shapes is merged into one shape, which loses the link between alternatives.
- The dashboard has no authentication. Run it inside a trusted network.

## Related projects

- [Faultline](https://github.com/RatneshwarPandey12220865/faultline) breaks dependencies on purpose and checks what survives
- [FlakeLens](https://github.com/RatneshwarPandey12220865/flakelens) finds out why tests are flaky
- [Rewind](https://github.com/RatneshwarPandey12220865/rewind) turns production failures into regression tests

## Licence

[MIT](LICENSE)
