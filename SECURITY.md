# Security policy

Gary runs commands and holds keys on your machine, so security reports matter a lot.

**Do not open a public issue for a vulnerability.** Report it privately through GitHub:
[Report a vulnerability](https://github.com/TheSolyboy/gary/security/advisories/new). Include
what an attacker can do, the steps to reproduce, and the version (`gary --version`).

You'll get an answer within a few days. Gary is in beta and only the newest `main` is supported.

What Gary protects and what it doesn't is described in [docs/security.md](docs/security.md).
One thing worth knowing up front: the web UI and the daemon give whoever holds the token shell
access to the machine. Keep `gary serve` on localhost or a private network, or put it behind an
access layer (for example Cloudflare Access) before you expose it to the internet.
