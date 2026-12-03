# Rex Connect Studio

A plain [Rex](https://www.superlogical.com/rex/docs) server running as a
[custom Seqera Studio](https://docs.seqera.io/platform-cloud/studios/custom-envs).
Rex is the primary tool, not a background service beside VS Code or TTYD.

This branch, `rex-connect`, is separate from the existing
[`rex` Studio](https://github.com/seqeralabs/custom-studios-examples/tree/rex).
That branch provides a browser terminal, optional Tailscale, and on-demand
Studio helpers. Those helpers are retained here for history but still target
the original `rex` image and its separate port. They are not the launch path
for this image.

## How it runs

```text
Seqera Connect entrypoint
  -> start-rex-studio.sh
     -> rex server run
        -> HTTP on 127.0.0.1:$CONNECT_TOOL_PORT
        -> private local Unix socket for SSH
```

Connect is the container entrypoint and supplies Studio integration. Rex stays
in the foreground so Connect can observe its exit and deliver shutdown signals.
The startup script creates a private runtime directory, which Studio shells
often lack. Rex state defaults to `$HOME/.local/state/rex` for checkpointing.
No systemd, TTYD or VS Code is needed.

The image uses Connect `0.15` and a checksum-verified Rex
`1.0.0-preview.3` archive, pinned to commit
`f70df2eaf1be2cf7ad83a000252f920a7c23819d`.

## Authentication and access

The HTTP listener uses Rex's `--allow-anonymous`, but binds only to container
loopback by default. Studio HTTPS traffic passes through Connect's Seqera OIDC
authentication before reaching that listener. Do not expose the backend
through a public port or assume that Rex performs a second authorization check.
Any process inside the Studio can access the listener and run programs as the
Studio user. Everyone authorized to reach this backend shares the same Rex
server and sessions.

A native Rex client must handle Connect's OIDC cookies to use the Studio HTTPS
URL. That integration is **not verified**. This image does not bypass Connect's
login, and it does not provide a browser terminal UI.

For immediate native-client access, enable **SSH Connection** when adding the
Studio. After configuring a local SSH alias with the username, host and port
shown by Platform, use:

```sh
rex -S ssh://my-rex-studio ls
```

Rex's SSH transport reaches the Unix socket. There is no separate port 7297
listener or local forwarding daemon in this image. Configure the alias on each
client machine. SSH authentication uses your Seqera profile key.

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

After this branch is published:

1. Select **Studios > Add Studio > Git repository**.
2. Use `https://github.com/seqeralabs/custom-studios-examples`, branch `rex-connect`.
3. Select a compatible compute environment, enable **SSH Connection**, and set
   a lifespan before starting it.

Platform reads `.seqera/studio-config.yaml` and builds the adjacent Dockerfile.
Starting a Studio incurs compute charges. This branch does not change an
existing Studio or publish a container image automatically.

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
