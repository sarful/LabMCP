# LabMCP 0.5.0 — Ubuntu source edition
**Developed by Sarful Hassan**. Unofficial reduced-scope derivative of DeskMCP v0.9.17 by edmen12, Apache-2.0. See gateway/LICENSE and gateway/UPSTREAM.md. The source bundle includes the full LabMCP gateway and GUI implementation, not the full upstream Windows product.

## Build from source
Ubuntu (ordinary user): install build/runtime tools if missing: `sudo apt install nodejs python3 python3-tk xdg-utils curl dpkg-dev`.
Run `bash scripts/build-deb.sh`. This stages unsigned local packages in `dist/` without installing them. No npm download is needed: the checked-in runtime JavaScript is the distributable source. For changes to core TypeScript, install a compatible TypeScript compiler in the gateway directory and run `node build-core.cjs`. If editing gateway.mjs directly, copy it to runtime/gateway.mjs before packaging. Do not run the gateway or GUI as root.

After reviewing and testing the source, close the old panel and stop any manually launched Gateway/Tunnel in their own terminals. Install both packages with `sudo apt install ./dist/LabMCP_0.5.0_all.deb ./dist/LabMCP_Control_Panel_0.5.0_all.deb`. Run `labmcp-ui` or launch LabMCP from Applications. Start in Read mode. Choose your dedicated project workspace, then start the Gateway. Full Control is not an OS sandbox.

## Changes
- Grid-managed shell prevents sidebar width being squeezed by content. Navigation measures actual font widths, switches to an icon rail with tooltips or a compact dropdown, and reflows cards and action buttons. Sky blue and navy branding retained.
- Workspace page shows selected directory plus active directory reported by the new Gateway health endpoint. Restart is required for workspace/profile changes. Older gateway versions do not report the active directory in health.
- Tunnel UI uses a separate profile, rejects a pre-existing listener on port 8080, checks local health and readiness for a running panel-owned process, and classifies startup failures without displaying raw logs or credentials. It never stops external processes. API key is not saved by the panel. A Ready label is not proof that ChatGPT can call tools. Real authentication/GUI startup against the official tunnel-client must still be tested.
- New `desktop_read_image` returns bounded PNG MCP image content for regular files in the selected workspace. Limit 2 MiB and 16 megapixels; signature/IHDR checks are not a full PNG decoder. No arbitrary external-path access, symlink paths or automatic desktop capture. Copy only the intended screenshot into the selected workspace or choose an appropriate dedicated workspace locally. To discover the new tool, refresh/rescan the existing ChatGPT LabMCP plugin when the new gateway is connected; do not create a duplicate tunnel.
- Original 10 tool names and schemas remain; 11 tools total. The gateway listens on loopback, default 8765. Existing security checks are retained; filesystem policy is not a hardened OS sandbox. Audit records metadata; read-only calls can append to the audit log.

## Tests
`python3 gateway/test_gateway.py gateway/runtime/gateway.mjs` (ordinary user; isolated temporary home and workspace). `xvfb-run -a -s '-screen 0 1600x1000x24' python3 tests/test_ui.py` for virtual-display responsive checks. See tests/ for results. Actual Ubuntu GNOME/Wayland, official tunnel live auth, image rendering in ChatGPT, ARM64, and production security certification are not covered by these tests. Native Tk styling does not reproduce the reference mockup's rounded glassmorphism; dark theme and native Computer Use are deferred. Browser automation and persistent command sessions are outside this release.

## Security
Never paste API keys into chat or source files. Revoke exposed keys. The source archive contains no user runtime credentials or personal project files. Full Control permits ordinary user Bash access outside the workspace. Do not expose the local endpoint to LAN or internet. Use the official OpenAI Tunnel Client separately; it is not bundled here.
