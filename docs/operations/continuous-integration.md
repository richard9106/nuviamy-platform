# Release checks and deployment timing

The release workflow is `.github/workflows/deploy.yml`. Pull requests and `main`
pushes run every release check. Production deployment remains restricted to
`main`, through GitHub OIDC and the existing AWS SSM deployment document.

## Parallel validation

- `checks` runs the full Django suite on PostgreSQL 16 with `--parallel 2`,
  plus the JavaScript, dependency, migration, production configuration, privacy,
  PostgreSQL role separation and backup/restore checks. Django creates separate
  disposable test databases for its workers. Production settings, password
  hashing, test discovery and database guards are unchanged.
- `package` runs independently: CloudFormation lint, Docker build, packaged
  runtime/static-asset checks, and isolated disposition/incident exercises.
- `test` preserves the existing status name as an aggregate gate. It runs even
  when a dependency fails or is skipped, and succeeds only when **both** jobs
  succeeded. Both deployment paths still require this gate.

`requirements-ci.txt` adds `tblib` only to the test environment so failures in
worker processes retain their tracebacks. It is not a production dependency.

The Docker build imports/exports GitHub Actions layer cache under `nuviamy-ci`.
It still pulls the base image and builds/tests the exact checked-out revision;
no application image is pushed to a registry. The first run populates the cache.
Only CI checkout content enters this build, never the production host `.env`.

Workflow cancellation remains disabled so an active production deployment cannot
be interrupted by a newer push. There are no path-based exclusions or reduced
test suites for frontend changes.

## Timing baseline

Before this change, successful run `46969351693` on 2026-12-02 took 7m25s
end-to-end. Its test job took 5m54s, including 3m48s for the serial Django suite.
The AWS deployment job took 1m22s. These are GitHub runner measurements, not
local benchmarks.

Measure the next successful GitHub runs before claiming a speed improvement:

```bash
gh run list --workflow deploy.yml --limit 5
gh run view RUN_ID --json jobs
```

Runner availability and cache population affect the total. Running two jobs
concurrently can reduce elapsed time without reducing total runner minutes.
If parallel tests fail, inspect their tracebacks and isolation rather than
skipping tests. `--parallel 1` is the diagnostic serial fallback.

## Local validation of this change

On 2026-12-02, all 1,084 tests passed with Python 3.12.14, PostgreSQL 16 and
two Django workers in a disposable local container (330.358s test time;
349.40s including database preparation/cleanup). This hardware is different
from the GitHub runner, so this is compatibility evidence, not a speed comparison.
Actionlint 1.7.12 accepted the workflow. The gate's actual shell commands were
checked against all 16 combinations of success/failure/cancelled/skipped;
only success/success passed. All previously named release checks are retained.
