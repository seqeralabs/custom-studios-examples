# OpenCode Studio Environment

Run [OpenCode v2](https://opencode.ai/v2/docs/) in Seqera Studios with its built-in web UI and [Seqera MCP](https://docs.seqera.io/platform-cloud/seqera-mcp/overview). Project files live on a writable Fusion data link, or inside the Studio when none is set. The SQLite session database runs locally and is backed up beside them using SQLite's online backup API.

> Each branch of [custom-studios-examples](https://github.com/seqeralabs/custom-studios-examples) contains a separate custom Studio. See `master` for the available examples.

## Connect Rune with Add SSH server

The Studio starts OpenCode's background service automatically. Platform's web
UI and Rune's native SSH connection reach that same server. Rune discovers the
service URL and password over SSH, then opens its own local tunnel; no pair
links or manually started service are needed.

Install `bin/opencode-studio` somewhere on your PATH. Set
`TOWER_ACCESS_TOKEN`, then run `opencode-studio doctor`. Create a private
Studio with SSH enabled:

```sh
opencode-studio new NAME --workspace ORG/WORKSPACE --compute-env NAME --lifespan 8
```

When the Studio is running, `new` prints and copies the SSH command. In Rune,
choose **Add SSH server** and paste it into **Host or SSH command**. Use
`opencode-studio ssh-command NAME` to print and copy it again. The `-l`
option is required because Platform SSH usernames contain `@`.

Use `opencode-studio ls` to inspect managed Studios, `stop NAME` to stop one,
or `rm NAME` to delete one after it has stopped. The launcher does not manage
passwords; Rune retrieves the service password through SSH discovery.

## Launch from Git Repository

1. In Seqera Platform, select **Studios → Add Studio → Git repository**.
2. Enter `https://github.com/seqeralabs/custom-studios-examples` and select branch **`opencode-server`**.
3. Select a compatible compute environment and configure the Studio image repository and push credentials if required.
4. Under **Mount data**, select a dedicated, writable data link.
5. Set `OPENCODE_DATA_LINK` to the displayed mount path, such as `/workspace/data/agent-state`.
6. Set `OPENCODE_SERVER_PASSWORD` to a strong password through the runtime environment. Supply a model provider API key and optionally `OPENCODE_MODEL`. To authenticate Seqera MCP without forwarding an OAuth callback port, set `SEQERA_ACCESS_TOKEN` to your Seqera Platform personal access token.
7. Keep the Studio **private**, then select **Add → Start**. Open the Studio and log into OpenCode with username **`opencode`** and your server password.
8. In the web UI, choose **Projects → Add project**, select `/workspace/data/agent-state/opencode/work`, then create a session in that project.

### SSH service discovery

Rune runs `opencode service status` over SSH. The container's `opencode`
wrapper restores the service's `XDG_*` and database paths for SSH commands,
so status and password lookup address the daemon started by the Studio runtime.
The service binds to Platform's `CONNECT_TOOL_PORT`, so its SSH-discovered URL
and the Platform web UI reach the same server process.

Data links must be selected in Platform; `studio-config.yaml` cannot declare them. When `OPENCODE_DATA_LINK` is set, startup refuses missing, unwritable or ordinary local paths unless local test mode is explicitly enabled.

### Starting without a data link or a password

Steps 4 to 6 are optional. The Studio also starts with nothing set, for example from a Studio template, and its startup log says which defaults it took.

- **No `OPENCODE_SERVER_PASSWORD`.** The service generates and stores a
  password in its owner-only service configuration. Rune retrieves it through
  SSH discovery; the password is not printed in Studio logs.
- **No `OPENCODE_DATA_LINK`.** Work files, config and database backups are kept in `/var/lib/opencode-studio/local/<instance>/` inside the Studio, in the layout shown under [Persistence](#persistence). You give up storage that outlives the Studio: only [Studio checkpoints](https://docs.seqera.io/platform-cloud/studios/managing) keep these files. Stopping and starting the same Studio brings them back as of its latest checkpoint, which Platform updates every five minutes and on stop, so an abrupt end can lose the newest changes. A Studio launched afresh starts empty, and nothing is written to a data link. Platform stores the checkpoints, which then hold these files and the session database, in the compute environment's work directory under `.studios/checkpoints`: restrict access to that storage as you would to a data link.

## Configuration

| Variable | Default | Purpose |
|----------|---------|---------|
| `OPENCODE_DATA_LINK` | Unset: storage inside the Studio | Existing writable data-link path beneath `/workspace/data` |
| `OPENCODE_INSTANCE` | `opencode` | Separate directory for each independent Studio |
| `OPENCODE_SERVER_PASSWORD` | Unset: generated and stored by the service | Optional fixed web/API password |
| `SEQERA_ACCESS_TOKEN` | Unset | Seqera MCP bearer token; otherwise OpenCode uses OAuth |
| `OPENCODE_MODEL` | OpenCode default | Provider/model ID; overrides the persisted model at launch |
| `OPENAI_API_KEY` | Unset | OpenAI model access |
| `ANTHROPIC_API_KEY` | Unset | Anthropic model access |
| `OPENROUTER_API_KEY` | Unset | OpenRouter model access |
| `OPENCODE_BACKUP_INTERVAL` | `60` | Seconds between database backups; minimum 5 |
| `CONNECT_TOOL_PORT` | Set by Platform | Web/API port; 3000 for local tests |

OpenCode **2.5.0**, Node.js **22.22.3** and Connect **0.15** are pinned in the Dockerfile. Use the runtime environment or OpenCode's provider connection UI for credentials. Keep secrets outside the build context and version control. The agent has access to the container environment and mounted files; only trusted users should access this Studio.

## Seqera MCP

The bundled global `opencode.json` uses the [v2 configuration shape](https://opencode.ai/v2/docs/mcp-servers/):

```json
{
  "$schema": "https://opencode.ai/config.json",
  "mcp": {
    "servers": {
      "seqera": {
        "type": "remote",
        "url": "https://mcp.seqera.io/mcp"
      }
    }
  }
}
```

With `SEQERA_ACCESS_TOKEN`, startup adds `oauth: false` and `Authorization: Bearer {env:SEQERA_ACCESS_TOKEN}` through `OPENCODE_CONFIG_CONTENT`. The token value is never written into the configuration file. Existing configuration and other MCP servers are preserved.

Without a token, authorize Seqera using OpenCode's MCP connection UI. OAuth's loopback callback runs on the Studio host, so remote authorization may require an SSH port forward. Verify the connection reports **connected** before asking for a read-only operation such as listing your available workspaces. MCP configuration alone does not establish authenticated access.

The persisted config is at `<data-link>/<instance>/config/opencode/opencode.json`. Edit it to add other MCP servers or change defaults. It is seeded only on first startup. Project config can override global settings according to [OpenCode's precedence rules](https://opencode.ai/v2/docs/config).

## Persistence

For the example mount above:

```text
/workspace/data/agent-state/opencode/
├── work/                        # Project files, directly on Fusion
├── config/opencode/             # Editable global config
└── state/opencode.db            # Consistent session database backup
```

The live database, WAL, cache, logs and runtime service files remain on local storage under `/var/lib/opencode-studio`. Startup restores the saved database when no local database exists. Every 60 seconds and on clean shutdown, SQLite creates a consistent local backup including committed WAL contents, checks its integrity, then replaces the saved backup. Stop with enough time for shutdown and the final backup; local Docker tests use a 60-second stop timeout.

The saved database may contain conversations, provider credentials and MCP authentication state. Restrict access to the backing data link and cloud prefix. Git undo snapshots, caches and other files outside the database are local and are not restored from this backup.

Use **one Studio per instance directory**. The writer lock prevents a second process on the same host; it is not a distributed lock. Stop the old Studio completely before reusing its instance in another Studio.

[Fusion uploads and consolidation](https://docs.seqera.io/platform-cloud/troubleshooting_and_faqs/studios_troubleshooting#data-and-storage) require a separate cloud readback check. Local SQLite backups and process restarts do not establish survival of an abruptly lost Fusion host. A killed process can lose database changes since the latest backup if its local storage is also lost; interrupted agent runs are not automatically replayed by this wrapper.

### Studio acceptance check

1. Confirm Seqera MCP is connected and can perform a read-only workspace listing.
2. Ask the agent to write `demo.txt` containing exactly `hello from OpenCode`, then read it back. Wait for the completed assistant answer.
3. Stop the **Studio** in Platform and wait for **stopped**. Check that shutdown reported `Final OpenCode database backup saved`.
4. In Data Explorer, independently download `opencode/state/opencode.db` and `opencode/work/demo.txt`. Confirm the marker and run `PRAGMA quick_check` against the downloaded database.
5. Start the same Studio with the same data link and instance. Confirm the completed conversation is present and the agent can read the marker again.

To verify Fusion restoration independently of Studio filesystem checkpoints, launch a **fresh Studio** with the same image, data link and instance after the original Studio is stopped. Confirm the complete transcript, tool results and file contents match. Keep only one writer running against the instance directory.

An image build or local test does not prove this live acceptance check passed.

## Build and Local Testing

```bash
python3 -m unittest discover -s .seqera/test -v
bats bin/test/opencode-studio.bats
docker build --platform=linux/amd64 \
  --build-arg CONNECT_CLIENT_VERSION=0.15 \
  -t opencode-studio .seqera
python3 .seqera/test/smoke.py opencode-studio
```

The unit tests cover WAL backup/restoration, failed-backup preservation, local database recovery, mount validation, service environment sharing, and status detection. Bats tests use stubbed Platform APIs to verify private SSH Studio creation and the exact Rune SSH command. The Docker smoke test confirms the service is running, both the service URL and Connect tool port see the same session, authentication is enforced, the SQLite snapshot restores, and an unset password is generated without appearing in logs. It makes no model requests. Seqera MCP authorization and live Fusion storage still require the Studio acceptance check above.

Create a private environment file **outside this repository** containing `OPENCODE_SERVER_PASSWORD` and any provider keys. Start a local preview:

```bash
docker volume create opencode-local
docker run --rm --platform=linux/amd64 \
  -p 127.0.0.1:3000:3000 --stop-timeout 60 \
  --mount source=opencode-local,target=/local-data \
  --env-file /absolute/path/to/private-opencode.env \
  -e OPENCODE_LOCAL_STORAGE=1 -e OPENCODE_DATA_LINK=/local-data \
  --entrypoint python3 opencode-studio /app/studio.py
```

Open <http://localhost:3000>. Login uses `opencode` and the password in your environment file. Reuse the volume with a fresh container to check database restoration. Keep `OPENCODE_LOCAL_STORAGE` unset in Platform. No pre-built image is published automatically.

To build with Wave, use `.seqera` as the context:

```bash
wave -f .seqera/Dockerfile --context .seqera \
  --platform linux/amd64 --await --tower-token "$TOWER_ACCESS_TOKEN"
```

## References

- [OpenCode v2 web server](https://opencode.ai/v2/docs/cli/web)
- [OpenCode v2 configuration](https://opencode.ai/v2/docs/config)
- [OpenCode v2 MCP servers](https://opencode.ai/v2/docs/mcp-servers/)
- [Seqera MCP authentication](https://docs.seqera.io/platform-cloud/seqera-mcp/overview)
- [Seqera Studios: Add from Git repository](https://docs.seqera.io/platform-cloud/studios/add-studio-git-repo)
