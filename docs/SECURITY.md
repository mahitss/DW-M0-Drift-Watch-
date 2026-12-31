# Security review | DW-M028

## 2026-12-31 recheck

Bandit 1.9.4 scanned 2,717 lines and skipped zero files. Its only finding
was B310 at `src/data/ingest.py:34` (medium severity, high confidence).
The ingestion URL remains fixed to HTTPS at UCI. No checks were suppressed.
pip-audit 2.10.1 reported one affected package in both the regular and
direct lock scans. All three commands exited 1.

[PyPI](https://pypi.org/project/pillow/) still listed 13.0.0 as the latest
release and the [advisory](https://github.com/advisories/GHSA-rr9w-vmjp-9cg9)
listed no patched version for CVE-2026-137940. The lock remains unchanged.
A repeat search found no direct PIL imports, ImageMath or `st.image` calls
in the three scanned trees. Keep the exposure review below open until
a fix is published and the updated lock passes regression and audit.

## DW-M017 baseline

**Scope:** Local research service, Python source and hashed dependency lock.
Two findings remain open. Neither scan produced a clean exit. This review
does not cover the host OS, image packages, Grafana plugins or penetration
testing. DW-M018 aligned application metadata to 1.6.0 without changing the audited lock.

## Reproduction and findings

From the repository root with Bandit 1.9.4 and pip-audit 2.10.1 installed
separately from the application, run the following. Each command exited 1.
No vulnerability IDs or source checks were suppressed.

```sh
bandit -r backend dashboard src
pip-audit -r requirements.lock
```

| Check | Observed result | Disposition |
| --- | --- | --- |
| Bandit | 2,696 lines, 0 files skipped, 0 low, 1 medium, 0 high | B310, high confidence. Reviewed and retained. |
| pip-audit | 1 vulnerability in 1 package | Pillow 13.0.0, CVE-2026-137940. Awaiting a patched release. |

### Pillow and the image-processing boundary

```text
Found 1 known vulnerability in 1 package
Name   Version ID              Fix Versions
------ ------- --------------- ------------
pillow 13.0.0  CVE-2026-137940
```

The [Pillow advisory](https://github.com/advisories/GHSA-rr9w-vmjp-9cg9)
identifies a process-crash risk during certain integer division or modulo
operations in ImageMath. It lists versions through 13.0.0 as affected and
no patched version at review time. A second direct scan of the pinned lock
with `--disable-pip --no-deps` found the same ID. No lock change was made.

Pillow is installed through Streamlit. A source search for PIL imports,
ImageMath and `st.image` found no direct use in `backend/`, `dashboard/`
or `src/`. The [dashboard](../dashboard/app.py) accepts CSV uploads.
The [API parser](../backend/upload.py) processes bounded tabular text.
Neither path decodes a user image or invokes ImageMath arithmetic.
The header or filename alone is not the control. The lack of an image
processing step is the relevant boundary. This review cannot exclude all
indirect uses in dependency code.

Keep image processing outside the service. Revisit this assessment before
adding image features or changing the UI dependency stack. When a patched
release becomes available, update the hashed lock using its recorded
compile command, check compatibility, rerun both scans and exercise the
dashboard and regression suite before deployment.

### B310 in the frozen UCI downloader

[src/data/ingest.py, line 34](../src/data/ingest.py#L34) uses
`urlopen(URL, timeout=30)`. Bandit flags the general URL-opening primitive.
The CLI uses a literal HTTPS UCI archive address. The monitoring routes do
not accept an ingestion URL or invoke the downloader on uploaded text.
[The URL regression check](../tests/test_m016.py) detects edits to the
constant. It does not constrain redirects, pin the publisher's identity
or validate downloaded bytes against a trusted checksum before use.

Run ingestion in a trusted environment with restricted egress. Review the
archive checksum against the approved dataset before retraining. Before
making the source configurable, review every redirect destination, bound
download and decompression sizes and verify the expected digest. No frozen
ingestion code or scanner configuration was changed.

## Operating boundary

- Keep services on loopback and the Compose network private. Provision
  distinct read, ingest and admin keys. With all keys absent, the API is
  open for local development. Prometheus has no built-in login here.
- Use the read key for scraping. Keep the Grafana bootstrap password
  separate from API keys. Restrict access to Docker and the Grafana volume.
- Use trusted HTTPS webhook receivers, verify HMAC signatures and deduplicate
  by run ID. Never enable the insecure webhook override on a shared deployment.
- Only load trusted serving artifacts. The shadow bundle checksum validates
  integrity without authenticating its publisher. No automatic promotion occurs.
- Require TLS, managed access, backup and recovery checks and a documented
  disposition of both findings before exposing this stack publicly.
