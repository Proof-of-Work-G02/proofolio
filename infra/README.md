# infra

Owner: Backend team.

| Folder | What it is |
|---|---|
| `compose/` | Local development stack (KAN-8): Postgres, SQS (ElasticMQ), S3 (RustFS) |
| `monitoring/` | Prometheus scrape config and alarm rules (BE-23); `prometheus` runs them locally under the `monitoring` Compose profile |
| `terraform/` | AWS portfolio hosting (BE-26) and the CloudWatch alarm stub (BE-23). AWS deployment depends on KAN-10. |

## Local stack

Needs Docker Desktop and the Python 3.12 backend environment described below. Local
infrastructure uses the example credentials.

```sh
python scripts/dev.py up      # the whole app: infrastructure, migrations, Core Backend, Website
                              # Service, CV and LinkedIn workers, render worker, site hosting, frontend
python scripts/dev.py up-infra  # only Postgres, ElasticMQ and S3, plus migrations from the host
python scripts/dev.py smoke   # prove every queue, DLQ and bucket works
python scripts/dev.py down    # stop (data is kept)
python scripts/dev.py reset   # stop, delete all data, start again
```

On Linux/macOS `make up`, `make up-infra`, `make smoke`, `make down`, `make reset` do the same.
For queue and object storage work, use `make up-infra` (or `python scripts/dev.py up --skip-migrations`
to also skip migrations).

`up` needs no host Python or Node: everything runs in containers. Open
http://localhost:5173 and press "Continue with demo account". Migrations run as the one-shot
services `migrate-core` and `migrate-website`. By default the fake LLM is used, so every CV
gives the same canned profile; for real AI set `LLM_PROVIDER=anthropic` and `ANTHROPIC_API_KEY`
in the shell before `up`. Published sites open at `http://<slug>.localtest.me`; if port 80 is
taken (IIS on Windows), set `HOSTING_HTTP_PORT=8088` and `PUBLIC_SITE_DOMAIN=localtest.me:8088`.
The GitHub worker starts only when `GITHUB_TOKEN` is set (in `.env` or the shell): it refuses
to run without one. Without a token, leave the GitHub field empty; a job that asks for GitHub
analysis waits for a worker that is not running until the Core Backend watchdog times it out.
Template thumbnails come from `STATIC_ASSET_BASE_URL`, which has no server locally; the
frontend falls back to its own copy in `apps/frontend/public/templates/`.
The frontend container runs the Vite dev server (the demo login button exists only there).
To run a service from your machine instead, stop its container
(`docker compose stop core-backend`) and start it from the host.
Configuration comes from `.env` if it exists, otherwise `.env.example`
(copy it: `cp .env.example .env`).

| What | From your machine | From a container in Compose |
|---|---|---|
| Postgres | `localhost:5432`, db/user/password `proofolio` | `postgres:5432` |
| SQS API | `http://localhost:9324` | `http://elasticmq:9324` |
| S3 API | `http://localhost:9000` | `http://s3:9000` |
| Prometheus (optional, `--profile monitoring`) | `http://localhost:9090` | |
| S3 web console | `http://localhost:9001/rustfs/console/index.html` (`proofolio` / `proofolio-secret`) | |

The Compose project is called `proofolio-dev`, so `down` and `reset` never touch
other Compose projects on the same machine.

### Queues

Six queues, each with its own dead-letter queue (DLQ). A message that is received
`maxReceiveCount` times without being deleted moves to the DLQ. Numbers come from
`docs/Design/Failure Handling Design.md` §4.2 and live in
`compose/elasticmq/elasticmq.conf` (and `compose/tools/stack.py`, which the smoke
test checks against the running server).

| Queue | DLQ | Visibility timeout | maxReceiveCount | Producer → consumer |
|---|---|---|---|---|
| `cv-extraction` | `cv-extraction-dlq` | 5 min | 3 | Core → CV Extraction |
| `github-analysis` | `github-analysis-dlq` | 10 min | 3 | Core → GitHub Analysis |
| `linkedin-extraction` | `linkedin-extraction-dlq` | 5 min | 3 | Core → LinkedIn Extraction |
| `website-generation` | `website-generation-dlq` | 10 min | 3 | Core → Website Service |
| `website-publishing` | `website-publishing-dlq` | 10 min | 3 | Website Service outbox → Website Publisher |
| `processing-results` | `processing-results-dlq` | 1 min | 5 | AI services and Website Service → Core |

DLQs keep messages 14 days; source queues keep the SQS default of 4 days.

### Buckets

All private (anonymous reads return 403).

| Bucket | Holds |
|---|---|
| `portfolio-uploads` | Uploaded CVs and LinkedIn PDFs |
| `extraction-results` | JSON results of the AI services |
| `published-websites` | Rendered static sites |

## Local portfolio hosting (BE-22)

The opt-in `hosting` profile adds Caddy on loopback ports 80 and 443 and a
private Python origin on the Compose network. Caddy proxies `*.localtest.me`
and strips browser credentials. The origin checks the complete hostname against
BE-20's slug format and reserved names, validates the original path, and fetches
`{slug}/{path}` from RustFS. Directory paths append `index.html`. The root
`{slug}/index.html` must exist before any file in a new prefix is served,
matching BE-21's index-last upload order. A takeover of an already-published
slug follows BE-21's existing in-place overwrite behavior. HTML and assets
require revalidation before reuse because publication can overwrite the same
URLs.

Bucket initialization stays private. A one-shot provisioner uses the
RustFS image's bundled `rc` to create or refresh a dedicated service account.
Its policy allows only `s3:GetObject` within prefixes of the published bucket.
The origin signs its S3 requests using Boto3 and receives only the reader's
credentials. Core's host-only session cookie stays scoped to the application.
Local hosting uses RustFS. BE-26 covers AWS and CloudFront separately.

### Start and try a sample in PowerShell

Run from the repository root. Set these values in the shell or your ignored
`.env`. Use a dedicated reader key for each development environment. Generate
the shell credentials only on first setup. The provisioner updates the
configured reader if it already exists.

| Variable | Local value |
|---|---|
| `HOSTING_S3_ACCESS_KEY_ID`, `HOSTING_S3_SECRET_ACCESS_KEY` | Required dedicated RustFS reader credentials |
| `S3_ACCESS_KEY_ID`, `S3_SECRET_ACCESS_KEY` | Existing RustFS credentials used by the one-shot provisioner |
| `S3_BUCKET_PUBLISHED_WEBSITES` | `published-websites` by default |
| `HOSTING_HTTP_PORT`, `HOSTING_HTTPS_PORT` | Loopback host ports, default `80` and `443` |
| `PUBLIC_SITE_DOMAIN` | Use `localtest.me` in the Website Service publisher environment |

```powershell
# First-time setup when supplying credentials in the shell
$env:HOSTING_S3_ACCESS_KEY_ID = 'portfolio-' + [guid]::NewGuid().ToString('N').Substring(0, 12)
$env:HOSTING_S3_SECRET_ACCESS_KEY = [guid]::NewGuid().ToString('N')
```

```powershell
$envFile = if (Test-Path -LiteralPath .env) { '.env' } else { '.env.example' }
$stack = @('compose', '--env-file', $envFile, '-f', 'infra/compose/docker-compose.yml', '--profile', 'hosting')
docker @stack up -d --wait --build hosting

$slug = 'mara-demo-' + [guid]::NewGuid().ToString('N').Substring(0, 8)
$upload = 'import sys; from stack import buckets, s3; s3().put_object(Bucket=buckets()[2], Key=sys.argv[1] + "/index.html", Body=b"<!doctype html><h1>Mara portfolio</h1>", ContentType="text/html; charset=utf-8")'
docker @stack run --rm --no-deps -T init python -c $upload $slug
$site = "$slug.localtest.me"
curl.exe --noproxy '*' --resolve "${site}:80:127.0.0.1" -i "http://$site/"
curl.exe --noproxy '*' --resolve "${site}:80:127.0.0.1" -I "http://$site/"
curl.exe --noproxy '*' --resolve 'unknown.localtest.me:80:127.0.0.1' -i 'http://unknown.localtest.me/'
curl.exe --noproxy '*' -I "http://localhost:9000/published-websites/$slug/index.html"
docker @stack run --rm --no-deps --build hosting-smoke
```

The direct RustFS request should return `403`. The smoke test uploads and
removes only its uniquely named sample objects. Use your configured bucket
and S3 port in the direct check if you changed the defaults.

To rotate the reader secret, keep the same access key ID, change
`HOSTING_S3_SECRET_ACCESS_KEY`, and run `docker @stack up -d --wait hosting`
again. Compose reruns provisioning and recreates the origin with the new
environment. To change the access key ID, revoke the old reader in RustFS after
the new one is in use.

### KAN-11 and HTTPS

When opting into hosting, set `PUBLIC_SITE_DOMAIN=localtest.me` in the
Website Service publisher environment and use the same published bucket.
The Publisher continues to return HTTPS URLs as required by the shared contract.
Caddy serves them using a local CA. Copy only its public certificate and pass it
to the test client.

```powershell
$ca = Join-Path ([System.IO.Path]::GetTempPath()) "proofolio-$slug-ca.crt"
docker @stack cp hosting:/data/caddy/pki/authorities/local/root.crt $ca
curl.exe --noproxy '*' --ssl-revoke-best-effort --cacert $ca --resolve "${site}:443:127.0.0.1" -i "https://$site/"
Remove-Item -LiteralPath $ca
```

The Windows curl option handles missing revocation information from the local
CA while retaining certificate and hostname verification.
For browser testing, use the HTTP URL directly or configure the test browser to
trust that CA. Compose does not install certificates on the host. For the BE-21
integration test, start the render worker, set `TEST_DATABASE_URL`,
`RENDER_WORKER_URL`, `AWS_ENDPOINT_URL_S3`, the existing RustFS writer
credentials and `HOSTING_TEST_URL=http://127.0.0.1:80`. Run
`tests/test_publisher.py::test_real_publisher_output_is_served_through_local_hosting`
from `services/website-service` using pytest.

If local DNS filters loopback answers, use `curl --resolve` as shown above.
If port 80 or 443 is occupied, set `HOSTING_HTTP_PORT` or `HOSTING_HTTPS_PORT`
and use that port in the client. For a nondefault HTTPS port, set
`PUBLIC_SITE_DOMAIN=localtest.me:<port>` in the Publisher so its links include it.
Keep the application on its own host, such as `localhost`.

## AWS portfolio hosting (BE-26)

`terraform/portfolio-hosting/` defines one distribution and one private S3 bucket
per environment. The viewer-request Function accepts `GET` and `HEAD` on a
single valid, nonreserved slug under the portfolio domain. It validates the
URI before rewriting it to `/{slug}/{path}` within S3's 1,024-byte key limit.
Root and directory URLs map to `index.html`. The default CloudFront hostname
and bare portfolio domain cannot serve tenant content. CloudFront requires
HTTPS and uses the S3 REST endpoint with an always-signing Origin Access
Control (OAC). The bucket policy grants
only `s3:GetObject` to the CloudFront service principal for this distribution.

For files other than the root index, the Function makes one OAC-signed
`HEAD /{slug}/index.html` call. Both `403` and `404` from the check mean the
request cannot proceed. Other origin statuses and network errors fail closed
with `503`. An S3 miss on the forwarded object can return `403` because the
reader has no `s3:ListBucket`. A known published URL is the check for broken
OAC access. Viewer cookies, authorization and query strings stay out of both
origin requests. CloudFront disables edge caching, and its response policy
requires browser revalidation of successful HTML and assets.

### Configuration and deployment prerequisites

| Terraform input | Value |
|---|---|
| `aws_region` | Region of the private published-sites bucket |
| `name_prefix` | Unique environment-specific prefix for CloudFront resources |
| `bucket_name` | Globally unique bucket name for published portfolios |
| `portfolio_domain` | Approved lowercase DNS suffix for portfolio sites, without `*.` or a scheme |
| `route53_zone_id` | Existing public zone ID for Terraform-managed DNS. Omit for externally managed DNS. |
| `certificate_arn` | Optional issued ACM certificate ARN in the distribution's AWS account and `us-east-1`, with the portfolio wildcard in its SANs. Required for external DNS or a portfolio suffix longer than 62 characters. |

With a Route 53 zone and no supplied certificate, Terraform requests
`*.{portfolio_domain}` in `us-east-1`. The suffix and `*.` must fit ACM's
64-character common name limit. Terraform creates its DNS validation record and
waits for issuance. Keep the validation record for renewal. The stack creates
wildcard `A` and `AAAA` aliases after granting OAC access. With external DNS,
have the DNS and certificate owners validate the ACM wildcard first, then
point the wildcard CNAME at the `distribution_domain` output after deployment.
Check for overlapping aliases and keep the application and API on their own
hostnames. [ACM and CloudFront requirements](https://docs.aws.amazon.com/AmazonCloudFront/latest/DeveloperGuide/cnames-and-https-requirements.html)

Agree with KAN-10 on the AWS account, Terraform state backend and deployment
role before rollout. The deployment role needs access to the chosen state and
the S3, CloudFront, ACM and optional Route 53 resources. Scope DNS changes to
the approved public zone and records. Choose CloudFront pay-as-you-go or Pro
or above for flat-rate billing. The index check adds one origin request per
asset request and has a one-second timeout. Function network calls require a
standard distribution without CloudFront continuous deployment. Use a standalone
sandbox distribution with a distinct wildcard. [Function network calls](https://docs.aws.amazon.com/AmazonCloudFront/latest/DeveloperGuide/helper-functions-network-calls.html)

### Website Publisher integration

Set `S3_BUCKET_PUBLISHED_WEBSITES` and `PUBLIC_SITE_DOMAIN` to the
`published_bucket_name` and `public_site_domain` outputs. Set `AWS_REGION` to
the AWS region and configure the existing SQS queue URLs,
`RENDER_WORKER_LAMBDA_FUNCTION` and `RENDERER_ALLOWED_VERSIONS`. Use the
Website Service task IAM role with `s3:PutObject` and `s3:DeleteObject` on
`published_object_arn`, `s3:ListBucket` on the bucket itself
(`arn:aws:s3:::{published_bucket_name}`; unpublish and delete list a site's
files before removing them), `lambda:InvokeFunction` on the configured function and its existing SQS
permissions. Leave the local S3 and SQS endpoint overrides and static S3 keys
unset in AWS. Enable the production publisher configuration after verifying the
distribution. The publisher keeps returning `https://{slug}.{PUBLIC_SITE_DOMAIN}`
through the existing publish flow.

### Verification

These commands run without AWS credentials. Initialization downloads the
locked provider from the registry. Run them from the repository root.

```sh
terraform fmt -check -recursive infra/terraform
terraform -chdir=infra/terraform/portfolio-hosting init -backend=false -input=false -lockfile=readonly
terraform -chdir=infra/terraform/portfolio-hosting validate
node --test infra/terraform/portfolio-hosting/tests/viewer-request.test.mjs
```

Once the approved sandbox distribution is deployed, use two disposable slugs
with different content at the same asset path and verify the following.

1. Wildcard DNS resolves over IPv4 and IPv6, the certificate matches both
   hosts, HTTP is rejected, and HTTPS `GET` and `HEAD` serve the right tenant.
2. With only assets uploaded for a new slug, the CDN denies asset access.
   After uploading its root index, the same asset succeeds. Anonymous direct
   S3 reads remain denied, including for files visible through CloudFront.
3. Reserved and invalid hosts, the default CloudFront hostname, ambiguous
   paths and unsupported methods cannot fetch tenant content. CloudFront can
   reject a method with its own `403` before the Function runs. Use
   `curl --path-as-is` to exercise path handling through the deployed edge.
4. Republish under one slug and fetch its HTML and assets at the same URLs.
   Check for updated bytes and `Cache-Control: no-cache`. A known-good asset
   should still load after an earlier request for a missing object.

CloudFront's `TestFunction` API cannot exercise network calls. The Node tests
stub the index check, so confirm OAC signing and real edge behavior through
the sandbox distribution.

### Republishing limits

The root-index gate protects a new prefix. When a later publish takes over an
existing slug, BE-21 overwrites files one at a time while the prior index still
exists. Readers can encounter mixed versions during a successful or failed
takeover, and files omitted from the new output stay in the bucket. Edge cache
settings cannot make that operation atomic.

## Database and development

### Database migrations

Install both service packages and the development tools from the repository root.
In PowerShell, run the following with the default Compose port and credentials.

```powershell
py -3.12 -m venv .venv
$proofolioPython = '.\.venv\Scripts\python.exe'
& $proofolioPython -m pip install ./services/_shared/python './services/core-backend[dev]' ./services/website-service
docker compose --env-file .env.example -f infra/compose/docker-compose.yml up -d --wait postgres
& $proofolioPython scripts/dev.py migrate
& $proofolioPython scripts/dev.py backend-test
$env:TEST_DATABASE_URL = 'postgresql://proofolio:proofolio@localhost:5432/postgres'
& $proofolioPython scripts/dev.py migration-test
```

`migrate` applies Core first, then Website. `up` also runs `migrate`. Set
`DATABASE_URL` in the shell or root `.env` for custom connection settings. The
shell takes precedence over `.env`, which falls back to `.env.example` when absent.
For a different local port or credentials, set the Compose `POSTGRES_*` values and
update both database URLs. The migration-test URL connects to the maintenance
database with a role that can create databases. The suite creates and drops only
its own randomly named databases on that server. The suite requires only PostgreSQL.

To drop the two application schemas and roll back both migration histories, run
the following against a disposable database. The command removes Proofolio data
from the database selected by `DATABASE_URL` and rolls back Website before Core.

```powershell
& $proofolioPython scripts/dev.py migrate-down
& $proofolioPython scripts/dev.py migrate
```

### Adding your service

Add a service to `compose/docker-compose.yml`, add it to `APP_SERVICES` in `scripts/dev.py`
so `make up` starts it, and use the in-network hosts from the table above
(`postgres`, `elasticmq`, `s3`), not `localhost`. Reuse the `queue-environment` and
`database-environment` blocks at the top of the file.

### Why RustFS and not MinIO

The design docs say MinIO. MinIO stopped publishing Docker images in 2025, so the
stack uses [RustFS](https://github.com/rustfs/rustfs) (Apache-2.0), which speaks the
same S3 API on the same ports. Code only sees an S3 endpoint URL, so nothing else
changes, and on AWS it is real S3.

### Troubleshooting

| Symptom | Fix |
|---|---|
| `Docker is installed but not running` | Start Docker Desktop |
| `port is already allocated` | Something else uses 5432/9000/9001/9324: change `POSTGRES_PORT`, `S3_PORT`, ... in `.env` |
| Smoke: `queue is not empty` | The DLQ check needs empty queues: `python scripts/dev.py reset` |
| Want to look at queues or files | Queues: `aws --endpoint-url http://localhost:9324 sqs list-queues` (any credentials); files: the S3 console (link above) |
