# GENZCLOUD Python SDK

**Build. Deploy. Ship.** | Developer Beta | v0.1.0

A small Python client for the official hosted GENZCLOUD API. This first release is deliberately read-only: it uses the Python standard library and requires no runtime dependencies. Built in Cambodia.

[Website](https://genzcloud.site/) · [Documentation](https://docs.genzcloud.site/) · [CLI](https://github.com/genzcloud-dev/genzcloud-cli) · [System status](https://genzcloud.site/status)

## Install

Requires Python 3.10 or newer.

```sh
python -m pip install https://github.com/genzcloud-dev/genzcloud-sdk-python/archive/refs/heads/main.zip
```

This is the GitHub source distribution, not a PyPI release. A GitHub installation may download standard Python build tools; the installed SDK itself needs only the standard library.

## Quick start

Public API health does not require authentication:

```python
from genzcloud import GenzcloudClient

cloud = GenzcloudClient()
print(cloud.health())
```

For authenticated reads, supply a **legitimately issued, authorized, currently valid CLI-scoped GENZCLOUD session token**. The public hosted API does not accept ordinary browser bearer tokens or GitHub tokens.

```python
import os
from genzcloud import GenzcloudClient

cloud = GenzcloudClient(token=os.environ.get("GENZCLOUD_TOKEN"))
me = cloud.get_current_user()
print(me.get("name"))
for project in cloud.list_projects():
    print(project["id"], project.get("name"), project.get("status"))
```

This SDK never reads credentials from the environment or local files itself. The example above reads a secret supplied by **your own authorized secret provider**. Official CLI device login needs direct human consent and issues a short-lived session (currently up to 12 hours). The CLI has no documented persistent CI credential or token-export flow. The SDK neither acquires, exports, refreshes, nor stores a credential on disk. If you do not legitimately have a supported scoped token, only public health is available. Never extract CLI caches, browser tokens, cookies or passwords. Never hardcode or print session tokens.

## Read deployments

Use a project and deployment ID from a project you are allowed to access:

```python
projects = cloud.list_projects()
if projects:
    project_id = projects[0]["id"]
    deployments = cloud.list_deployments(project_id)
    if deployments:
        deployment_id = deployments[0]["id"]
        current = cloud.get_deployment(project_id, deployment_id)
        print(current["status"])
        for entry in cloud.get_deployment_logs(project_id, deployment_id):
            print(entry.get("step"), entry.get("line"))
```

Logs can contain sensitive project output. Inspect them locally and avoid publishing or forwarding them without reviewing their contents.

## Methods

| Method | Result |
| --- | --- |
| health() | Public platform API health |
| get_current_user() | Authenticated user object |
| get_project_defaults() | Current project defaults |
| list_projects() | Projects available to the current session |
| list_deployments(project_id) | Deployments for an authorized project |
| get_deployment_detail(project_id, deployment_id) | Full deployment-detail object, including available logs |
| get_deployment(project_id, deployment_id) | One deployment's status/metadata |
| get_deployment_logs(project_id, deployment_id) | Available log array from the deployment-detail endpoint |

All calls use documented GET endpoints under the official HTTPS origin and return decoded Python dictionaries/lists. Paginated lists are bounded to 100 pages (100 items per request), and response bodies to 8 MiB. Logs come from deployment detail; the dashboard streaming endpoint is not used. Fields may change during Developer Beta.

The optional timeout argument controls the per-request socket timeout (1–60 seconds, default 30). This is not a total wall-clock deadline; large or slow responses may take longer. Automatic retries are disabled, including on rate limits.

## Errors

```python
from genzcloud import GenzcloudClient, GenzcloudError

try:
    print(GenzcloudClient().health())
except GenzcloudError as error:
    print(error.code, error.status, str(error))
```

Only fixed, safe messages and HTTP status codes are included in SDK errors; raw response errors, headers and credentials are not echoed. On HTTP 401 obtain a valid officially authorized session if available. On HTTP 403 check developer approval and resource permission. Respect HTTP 429 and retry only when permitted.

## Security and scope

- All requests are GET-only and restricted to https://genzcloud.site/api, with verified TLS, no redirects and no environment proxy routing.
- No credential is sent with public health. Authenticated reads require an explicit scoped token.
- No deployment writes, project creation, login, logout, token extraction, refresh, admin API, telemetry or credential persistence.
- Existing server user/project authorization, Developer Beta approvals, rate limits and browser verification remain authoritative; the SDK does not bypass them.
- This is a preview SDK, not a promise of permanent access or support for backend runtimes or payments.

## Develop

```sh
python -m pip install -e .
python -m unittest discover -s tests -v
```

To build a source distribution and wheel with the standard Python build frontend:

```sh
python -m pip install build
python -m build
```

Tests exercise the package's imported public interface with mocked HTTP, synthetic tokens and response fixtures. They do not contact production or use real credentials. CI checks package installation and tests on Windows, Linux, and macOS with Python 3.10 and 3.13. This public source is not published on PyPI and no open-source license grant is implied.
