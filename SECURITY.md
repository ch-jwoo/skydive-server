# Security policy

Report issues privately via [GitHub security advisories](https://github.com/ch-jwoo/skydive-server/security/advisories/new). Include a minimal synthetic example and the commit ID. Never attach session keys, ticket files, database records, screenshots of personal content or unredacted logs. Only the latest main revision is maintained.

## Trust boundary

The server listens on Windows IPv4 loopback port 47826. A new 32-byte key is created in LOCALAPPDATA/skydive-server.session with a protected current-user Windows DACL. Clients verify the server challenge before transmitting task text. HMAC authenticates requests and responses. This protocol does not encrypt traffic. Never forward the port or share the key.

Every process with key access is trusted, including Windows processes started by WSL. There is no Orca identity check, process allowlist, sandbox, per-client ticket isolation or semantic task filter. Any key holder can stop the server and submit arbitrary Skydive task text. Only start the server if you trust all local code, agents and plugins. Do not run unattended on a shared desktop.

Skydive can see and control the screen. Keep secrets, financial actions, deletion, outbound messages and permission dialogs out of tasks. Treat results and screen content as untrusted. Requests and results may persist in shell history, process arguments, local app storage and service records. Use guarded stdin to reduce command-line exposure.

## Elevation and updates

Start only a reviewed revision from a trusted local directory, preferably protected against modification by normal processes. Verify the Python installation and upstream CLI separately. Developers using `start --build-local` must also trust the compiler and SDK. Do not elevate a contributor checkout or a writable network share. Isolated Python and hashes limit accidental changes. The reviewed launcher pins both the release ZIP and executable by SHA-256. Treat CI artifacts as candidates until independently reviewed. A checksum supplied alongside a download cannot authorize it. The installer reads only the expected archive entries and places the executable in a per-user cache. The launcher checks source snapshots for developer builds and holds CLI and adapter executables against writes during execution. These checks cannot establish provenance if the launcher, Python runtime, dependencies or host are already compromised. There is no Authenticode signature from this project.

Close the server before updates. After a crash, confirm the process is gone and inspect Skydive for pending work before removing a leftover session key. Never retry uncertain requests or clear unidentified drafts. Report any unexpected elevation prompt or unintended action immediately.

Guarded draft handling stores only text, encrypted with Windows DPAPI for the current user and bound to the ticket and task store. Default `submit` replaces the existing text. On matched success the adapter deletes the verified backup without writing to the composer. Save anything you want to keep before submission. The temporary file is named after the ticket with a .draft extension in the CLI ticket directory. It can survive a crash, pending task or restoration conflict. Other processes under the same Windows user remain within the trust boundary. Do not include drafts or backup files in reports. UI automation cannot make simultaneous user edits atomic.
