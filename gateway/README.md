# LabMCP Ubuntu Preview 0.5.0

Unofficial Linux headless derivative of DeskMCP v0.9.17 by edmen12 (Apache-2.0). See UPSTREAM.md and LICENSE. This is a runnable reduced-scope gateway, not a renaming of the complete DeskMCP desktop application. No Windows binaries or npm dependencies are included.

## Install on Ubuntu

Open Terminal in the folder containing the downloaded file:

```bash
sudo apt update
sudo apt install ./LabMCP_0.5.0_all.deb
labmcp version
labmcp start
```

The Debian package depends on Node.js >=18, curl and bash. APT can fetch missing dependencies from your configured Ubuntu repositories. No npm or Node.js 24 is required for this reduced edition. Stop with Ctrl+C. Do not run the gateway with sudo. It is not started automatically on install and runs only in the foreground. Package files are architecture-independent JavaScript. The available Node.js package must support your hardware.

In another terminal:

```bash
labmcp status
```

Default workspace: `~/LabMCP-Workspace`. To use your own project directory (must already exist):

```bash
labmcp start --workspace "$HOME/Projects" --profile read-only
```

Stop the first gateway before starting another on the same port. To permit file writes, use `--profile workspace-write`. To enable one bounded Bash command at a time, use `--profile full-control`. All starts default to read-only; the elevated profile is not persisted. The gateway listens on `127.0.0.1:8765` by default. `--port` changes the port. `labmcp status PORT` queries a nondefault port.

## ChatGPT connection via official OpenAI Tunnel Client

Live account pairing was not tested. Your account must support Tunnel-based custom MCP plugins in Chat Mode. Follow the current instructions in https://github.com/openai/tunnel-client/blob/master/docs/end-user-guide.md and download the correct Linux binary from https://github.com/openai/tunnel-client/releases/latest . Install the verified binary as instructed by OpenAI; make sure `tunnel-client --help` works. Do not reuse a tunnel that is actively routing to another computer. Create a new tunnel for LabMCP in the OpenAI Platform and obtain a runtime key with the required Tunnels Read + Use permissions. Never paste the runtime key into ChatGPT.

Keep LabMCP running in the first terminal. In a separate Bash terminal:

```bash
tunnel-client init --sample sample_mcp_remote_no_auth --profile labmcp --tunnel-id YOUR_TUNNEL_ID --mcp-server-url http://127.0.0.1:8765/mcp
read -rsp 'Tunnel Runtime API Key: ' CONTROL_PLANE_API_KEY; echo
export CONTROL_PLANE_API_KEY
tunnel-client run --profile labmcp
```

Replace YOUR_TUNNEL_ID with the actual tunnel ID, not the API key. The read command avoids storing the key in shell history. After stopping the tunnel with Ctrl+C, run `unset CONTROL_PLANE_API_KEY`. In ChatGPT's Plugins settings, if your account offers New plugin / Tunnel, use name LabMCP, Connection Tunnel, select your LabMCP tunnel, follow the authorization confirmation and scan tools. This preview exposes 11 tools rather than the original 27. If the UI or tunnel protocol differs, follow the current OpenAI instructions. There is no guarantee that ChatGPT's current client will accept this preview's limited MCP transport.

Suggested first read-only test prompt: Use LabMCP to check desktop_policy_status and list the configured workspace only. Do not modify files or run commands.

## Features and limitations

11 tools: desktop_policy_status, desktop_read_file, desktop_read_image, desktop_list_directory, desktop_get_file_info, desktop_search, desktop_create_directory, desktop_write_file, desktop_edit_file, desktop_move_file, desktop_run_command.

- Local HTTP JSON MCP transport: initialize, ping, tools/list, tools/call and notifications; supports handshake-era protocol versions 2025-11-25, 2025-06-18, 2025-03-26. No streaming, SSE, modern 2026-07-28 discovery, resource subscriptions or full SDK conformance claim.
- Read/write tools use original DeskMCP-derived lexical and canonical workspace checks and fresh read-before-write observation IDs. File tools reject sensitive paths, regular-file hardlinks and special files. Search is a bounded literal search, not the original ripgrep implementation. UTF-8 text up to 5 MiB; PNG image transfer up to 2 MiB and 16 megapixels via desktop_read_image. No PDF/Office/general binary support. Move is same-filesystem only.
- `full-control` allows arbitrary Bash commands with ordinary user privileges. Working-directory validation is NOT a process sandbox; terminal commands can reach outside the workspace and read files the user account can access, including secrets. Commands are limited to 30 seconds, one at a time, with bounded output and best-effort process-group cleanup. Detached/escaping processes are not contained; no persistent dev-server sessions. Use only with a trusted MCP client. Prefer read-only or workspace-write.
- The gateway is loopback-only, has Host/Origin checks, but does not authenticate other local clients. Do not expose its port to the internet or a LAN. Do not run on an untrusted multi-user host. Do not treat filesystem checks as an OS sandbox against local races or adversarial processes. Use a dedicated least-privilege user/workspace where appropriate.
- Audit log: `~/.local/state/labmcp/audit.jsonl`. Logs metadata, not file content or terminal command arguments. Does not prove security or complete upstream parity.
- Missing in gateway alone (GUI companion is in control-panel/): browser automation, Agent Desktop, Computer Use, persistent process sessions, task/artifact/skill tools, dynamic MCP and OAuth secret store. No autostart or automatic update mechanism.

## Test evidence

`../tests/gateway-results.txt` records local integration checks on Debian 13 x86_64 / Node.js 22.16.0, not on a physical Ubuntu laptop. No official MCP SDK client, OpenAI Tunnel, ChatGPT end-to-end or Ubuntu-specific acceptance test was performed. Node.js 18 compatibility and ARM64 execution have not been tested. The original DeskMCP Node.js 24/npm dependency build was blocked by registry DNS failure. This preview deliberately uses a smaller dependency-free runtime.

## Uninstall

Stop the gateway and Tunnel with Ctrl+C, then `sudo apt remove labmcp`. Your workspace and user audit state are not removed. Revoke the dedicated Tunnel in the OpenAI Platform if no longer needed.
