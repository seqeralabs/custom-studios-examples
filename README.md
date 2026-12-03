# Rex Connect Studio

A plain [Rex](https://www.superlogical.com/rex/docs) server running as a
[custom Seqera Studio](https://docs.seqera.io/platform-cloud/studios/custom-envs).
Rex is the primary tool, not a background service beside VS Code or TTYD.

**SSH is the only supported remote connection method for this example.**
Do not add the Studio's public HTTPS URL as a Rex remote host. Native Rex does
not currently complete Seqera Connect's login flow. See
[the HTTPS investigation](docs/https-investigation.md) for the evidence and
where work stopped.

This branch, `rex-connect`, is separate from the existing
[`rex` Studio](https://github.com/seqeralabs/custom-studios-examples/tree/rex).
That branch provides a browser terminal and optional Tailscale. This branch
also includes the on-demand launcher and Lua command-palette actions, updated
to create this image and tunnel its loopback HTTP port over SSH.

## How it runs

```text
Seqera Connect entrypoint
  -> start-rex-studio.sh
     -> rex server run
        -> HTTP on 127.0.0.1:$CONNECT_TOOL_PORT
        -> HTTP on 127.0.0.1:7297 for SSH TCP forwarding
        -> private local Unix socket for direct ssh:// access
```

Connect is the container entrypoint and supplies Studio integration. Rex stays
in the foreground so Connect can observe its exit and deliver shutdown signals.
The startup script creates a private runtime directory, which Studio shells
often lack. Rex state defaults to `$HOME/.local/state/rex` for checkpointing.
No systemd, TTYD or VS Code is needed.

The image uses Connect `0.15` and a checksum-verified Rex
`1.0.0-preview.3` archive, pinned to commit
`f70df2eaf1be2cf7ad83a000252f920a7c23819d`.

## Supported remote access: SSH

Enable **SSH Connection** when adding the Studio and register your SSH public
key in your Seqera Platform profile.

The [Lua launcher](#lua-command-palette-actions) manages an SSH TCP tunnel and
prints a local address to add in the Rex app. Although that address starts
with `http://127.0.0.1`, the connection to the Studio travels through
authenticated SSH, not public anonymous HTTP.

For a manual connection, replace `SSH_PORT`, `SSH_USER`, and `SSH_HOST` with
the connection details shown by Platform, then keep this command running:

```sh
ssh -N -o ExitOnForwardFailure=yes \
  -p SSH_PORT -l SSH_USER \
  -L 127.0.0.1:17297:127.0.0.1:7297 SSH_HOST
```

In Rex, choose **Add Remote Host…** and enter `http://127.0.0.1:17297`.
From another terminal, verify it with:

```sh
rex -S http://127.0.0.1:17297 ls
```

Use `-l` for the Studio username because it contains `@`. The tunnel must run
on the same computer as the Rex client. If the Studio stops or expires, the
connection ends; restart the Studio and tunnel before retrying.

Rex also supports `ssh://` endpoints through a local SSH alias configured with
Platform's host, port, and username:

```sh
rex -S ssh://my-rex-studio ls
```

That transport invokes the remote Rex CLI and reaches its Unix socket. The
launcher uses TCP forwarding instead because deployed Connect gateways may
reject Unix-socket forwarding. Both paths reach the same Rex process.

### Internal HTTP and the public Studio URL

The image keeps loopback HTTP listeners for Connect and SSH forwarding.
They use `--allow-anonymous` but are not bound to a public interface by default.
Do not expose them publicly or disable Seqera authentication. Any process
inside the Studio can reach these listeners and run commands as its user.

Connect authenticates public Studio HTTPS requests through Seqera OIDC.
The native Mac app failed with misleading account-selection errors; adding
`root@` did not fix it. HTTP/WebSocket terminal execution was verified only
with a temporary, authenticated cookie adapter. That adapter is not shipped,
and **direct Studio HTTPS is not a usable connection option in this example**.
The image does not provide a browser terminal UI.

## Build and test locally

Build the Studio target:

```sh
docker build --platform=linux/amd64 -t rex-connect:amd64 .seqera
bash tests/rex-connect-smoke.sh rex-connect:amd64 linux/amd64
```

On Apple Silicon, also test native terminal execution:

```sh
docker build --platform=linux/arm64 -t rex-connect:arm64 .seqera
bash tests/rex-connect-smoke.sh rex-connect:arm64 linux/arm64
```

The smoke test overrides Connect's entrypoint, which requires Platform launch
credentials. It checks the actual Rex image over HTTP and its Unix socket,
creates a terminal, and verifies graceful shutdown and saved-session restore.
It does not prove a cloud Studio launch or OIDC integration. It removes only
the disposable container it creates.

For manual local use, Docker must reach the container port. Override the bind
address but publish it only on the host's loopback:

```sh
docker run --rm --name rex-connect-local \
  -p 127.0.0.1:17297:3000 \
  -e CONNECT_TOOL_PORT=3000 -e REX_HTTP_BIND=0.0.0.0 \
  --entrypoint /usr/local/bin/start-rex-studio.sh rex-connect:amd64
```

Then, from another terminal:

```sh
rex -S http://127.0.0.1:17297 ls
```

## Add to Seqera Studios

1. Select **Studios > Add Studio > Git repository**.
2. Use `https://github.com/seqeralabs/custom-studios-examples`, branch `rex-connect`.
3. Select a compatible compute environment, enable **SSH Connection**, and set
   a lifespan before starting it.

Platform reads `.seqera/studio-config.yaml` and builds the adjacent Dockerfile.
Starting a Studio incurs compute charges. This branch does not change an
existing Studio or publish a container image automatically.

## Lua command-palette actions

Install the client-side launcher from this branch:

```sh
curl -fsSL https://raw.githubusercontent.com/seqeralabs/custom-studios-examples/rex-connect/install.sh | sh
```

Set `TOWER_ACCESS_TOKEN` and `REX_STUDIO_WORKSPACE=org/workspace` in your local
shell environment, then run `rex-studio doctor`. Do not put tokens in Lua
configuration or the container image.

Add the contents of [rex-actions.lua](rex-actions.lua) to your client Rex config,
or save it locally and load it with `dofile("/absolute/path/rex-actions.lua")`.
Use your configuration's source when the deployed config is managed.
Run `rex config check` and `rex config reload` afterwards.

The actions are **New Seqera Studio** and **List Seqera Studios**. New runs
`rex-studio new`, which creates a private, SSH-enabled Studio from `rex-connect`,
keeps its SSH tunnel running through launchd or systemd, and adds a local HTTP
Rex host. The tunnel forwards to the private `127.0.0.1:7297` listener. This uses the
same Rex server that listens on Connect's tool port and needs no OIDC
integration in the native client. There is no second Rex process.

Creating a Studio incurs compute charges. The launcher defaults to a 12-hour
lifespan; use `rex-studio new NAME --lifespan HOURS` for a shorter session.
The Lua actions run on the client, so no Platform token needs to be installed
in the remote image. Use `bats tests/rex-studio.bats` to test the launcher.

## Runtime settings

| Variable            | Default                                           | Purpose                                                                |
| ------------------- | ------------------------------------------------- | ---------------------------------------------------------------------- |
| `CONNECT_TOOL_PORT` | Set by Connect                                    | Required HTTP port, between 1 and 65535                                |
| `REX_HTTP_BIND`     | `127.0.0.1`                                       | Backend bind address. Override only for isolated local Docker testing. |
| `XDG_RUNTIME_DIR`   | `/run/user/<uid>`                                 | Owner-only directory holding the Unix socket                           |
| `REX_STATE_DIR`     | `$XDG_STATE_HOME/rex` or `$HOME/.local/state/rex` | Rex state saved on shutdown                                            |

Additional arguments passed directly to `start-rex-studio.sh` become
`rex server run` arguments. Do not put credentials in those arguments.

## References

- [Connect-based TTYD image](https://github.com/seqeralabs/custom-studios-examples/tree/ttyd/.seqera)
- [Rex remote access](https://www.superlogical.com/rex/docs/linux/remote-access)
- [Git-based Studio configuration](https://docs.seqera.io/platform-cloud/studios/add-studio-git-repo)
