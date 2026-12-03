# Studio HTTPS investigation handoff

Investigated on 2026-12-03. **SSH is the only supported remote access method
for this example.** The direct Studio HTTPS workflow remains unresolved.
This note records the stopping point, not an alternative setup procedure.

## Intended workflow

Paste the Studio's public HTTPS URL into Rex's Add Remote Host dialog and
connect without an SSH tunnel. Keep Seqera authentication in front of the
server. Anonymous access to the public internet was never the intended fix.

## Deployed configuration and results

The experiment deployed exact repository commit
`004af6b6d6e55fce4b4fa62bbe7f25711318f7e6` into a private Studio with a
four-hour lifespan. It used Connect `0.15` and Rex `1.0.0-preview.3`, pinned to
Rex commit `f70df2eaf1be2cf7ad83a000252f920a7c23819d`.

One personal Rex server ran as root, with a local Unix socket and anonymous
HTTP listeners bound to loopback. Connect's tool tunnel reached one listener;
SSH TCP forwarding reached port 7297. This already implements anonymous HTTP
behind Seqera authentication. No public anonymous listener was required.

Observed results:

| Check | Result |
|---|---|
| Exact source | Platform's resolved commit and deployed startup-script SHA-256 matched the published source. |
| SSH | Native Mac Rex created a cloud session and terminal and captured `CONNECT_SSH_TERMINAL_OK`. |
| Authenticated Connect HTTPS | Five WebSocket upgrades returned HTTP 101, followed by a real terminal returning `CONNECT_HTTPS_TERMINAL_OK`. |
| Same process | SSH and HTTPS returned the same Rex host ID and instance ID; process inspection found one Rex process. |
| Unauthenticated HTTPS | A fresh request to `/api/control` returned HTTP 302 to Seqera authorization. |
| HTTP without TLS | The public HTTP URL redirected to HTTPS with HTTP 301. |
| Explicit root account | Authenticated Connect HTTPS accepted root and a terminal returned `CONNECT_ROOT_HTTPS_TERMINAL_OK`. |
| Native direct URL | The CLI timed out. The Mac app did not complete a connection or present a working login flow. |

The authenticated HTTPS tests used a **temporary client-side adapter**. It
completed the normal OIDC flow using an existing authorized Platform token,
held the resulting cookie only in memory, and added that cookie to TLS
WebSocket requests. The adapter, its listeners, credential pipes, and test
sessions were removed. It is not included in the image or launcher and is
not proof that the unmodified native client supports the public URL.

The test Studio ID was `60f8977c`; its hostname was
`a60f8977c.connect.cloud.seqera.io`. These are historical test identifiers,
not reusable endpoints. The Studio was configured to expire automatically.
Do not assume it is still running or extend its lifespan without authorization.

## What Connect requires

The inspected Connect viewer path reads the `connect-auth-tokens` cookie,
or consumes a one-time `connect-exch-token` and sets that cookie. It validates
both the access token's Studio-specific view permission and the ID token.
A normal Platform bearer token is not read as viewer authentication on this
path. Missing credentials cause an OIDC redirect before traffic reaches Rex.

The existing API token could authenticate the normal Platform `/api/authorize`
step. Completing the callback and exchange produced a valid Studio cookie;
subsequent requests upgraded successfully. This required no router changes.

Commit-pinned Connect sources:

- [Viewer authentication and credential extraction](https://github.com/seqeralabs/connect/blob/214976b855b52f544daa4bab47e92dfcfa9aa07c/proxy/auth.go)
- [View and ID token validation](https://github.com/seqeralabs/connect/blob/214976b855b52f544daa4bab47e92dfcfa9aa07c/proxy/authenticator/authenticator.go)
- [Configured tool and SSH tunnels](https://github.com/seqeralabs/connect/blob/214976b855b52f544daa4bab47e92dfcfa9aa07c/client/config.go)

This source revision was inspected during research; it is not asserted to be
the exact deployed Cloud router revision. No shared router authentication or
deployment was changed.

## Focused client reproduction

Two local loopback fixtures forwarded to the same known-working Rex backend.
The control forwarded directly. The other fixture first returned a synthetic
cookie and an HTTP 302 redirect to the original `/api/control` path.

Both the installed CLI and a checksum-verified preview.3 CLI connected through
the control but failed through the cookie redirect. The preview.3 test
observed 74 requests in four seconds, none containing the cookie. This traffic
was confined to the local fixture; it was not a load test of Connect.

The installed Rex binary's Go build metadata identified
`github.com/coder/websocket v1.8.15`. A self-contained TLS test using that exact
library version reproduced the failure without cookie persistence, then
succeeded with an HTTP client cookie jar:

```text
PASS TestMissingCookieJarReproducesNativeFailure
PASS TestCookieJarCompletesSecureRedirectAndUpgrade
```

The second test asserts one HTTP 101 upgrade after a Secure cookie survives
the redirect. It tests the post-login exchange, not initial user authentication.

[Exact WebSocket-library source](https://github.com/coder/websocket/blob/v1.8.15/dial.go)
exposes `DialOptions.HTTPClient` and `DialOptions.HTTPHeader`. Its default HTTP
client has no cookie jar. Its redirect wrapper also supplies no default
redirect limit when the caller supplies none, allowing repeated redirects
until the request deadline.

This is evidence for a client transport fix. It is not a patch integrated
into Rex, and the Mac app's HTTP implementation was not inspected.

## Native Mac app errors

The user tested the actual Add Remote Host dialog:

- Without an account prefix, it reported that the host serves more than one
  account and requested `name@host`.
- With `root@`, it reported that the host refused account root.

Root exists and works both directly and through authenticated Connect HTTPS.
Adding an account prefix therefore does not solve this configuration. These
messages should not lead to changing PAM, enabling a multi-user login server,
or relaxing account permissions. The precise native error-to-status mapping
remains unverified without Rex client source.

## Developer Mode and API limits

The local server advertised 74 methods and the deployed preview.3 server
advertised 82. Both `hosts.put` schemas exposed these fields:

```text
id, label, endpoints, icon, host_id, added_from, updated_at, source
```

Neither advertised cookies, custom HTTP headers, OAuth configuration or a
credential callback. The native client's advertised actions likewise exposed
no per-host authentication hook. `client.perform` can invoke declared actions;
it cannot add a new native networking capability. `client.set_script` loads
Lua bindings, not arbitrary native transport code.

Developer access in this investigation meant Developer Mode and these API
schemas, not a Rex source checkout. It did not provide a supported way to
apply the tested cookie fix to the installed client.

## Where to resume

The next implementation belongs in native-client authentication, unless a
supported Rex authentication extension point becomes available. It needs:

- A login flow that obtains the authorized Studio cookie.
- Cookie persistence shared across control and data WebSocket connections,
  with correct origin, Secure, path, public-suffix and expiry handling.
- Bounded redirects and retry backoff, plus reauthentication after expiry.
- No credentials embedded in saved host URLs or sent to unrelated origins.

First re-run the smallest cookie-redirect reproduction, then test the native
Mac app against a fresh private Studio. Developer Mode alone is not evidence
that a cookie jar or login handler can be configured through the server API.
Do not mark direct HTTPS supported until an unmodified user workflow can
connect from Add Remote Host without the temporary adapter.

Local investigation artifacts were saved on Seqeratop under:

```text
/tmp/pe-verify/custom-studios-examples/2026-12-03-1107/
/tmp/rex-direct-url-research/
/tmp/rex-http-auth-probe/
```

These include redacted transcripts, API schemas, the failing native-client
fixture, and the passing library-level test. They are temporary artifacts,
not durable repository dependencies. This note preserves the findings needed
to continue if those folders are gone. No token or cookie values belong here.
