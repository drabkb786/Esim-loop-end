# Esim Loop End

A proposed Python proxy and tunneling engine for authorized eSIM, physical SIM and other IP connections. The first design goal is to restore connectivity for **new requests after a network interruption** while keeping local listeners available. An interrupted TCP session cannot safely be replayed.

**Phase 1 complete · 13 December 2026**

This repository currently contains research and a development plan. There is no installable engine or verified protocol release yet.

## Research and delivery plan

| Start here | What it covers |
|---|---|
| [Five-phase roadmap](docs/ROADMAP.md) | Work packages, implementation order, deliverables and acceptance criteria |
| [Phase 1 source review](docs/PHASE-1.md) | Eight requested repositories, their strongest features, limitations and pinned source links |
| [Dependencies and licenses](docs/DEPENDENCIES.md) | Seven additional projects, version comparisons, advisory checks and distribution decisions |
| [Architecture](docs/ARCHITECTURE.md) | Listener and gateway boundaries, protocol contracts, retry policy, failover and security |
| [Verification and mobile compatibility](docs/VERIFICATION.md) | 28 test cases, Loop investigation, physical-device evidence and performance targets |
| [Source inventory](docs/research/sources.json) | Commit IDs, file paths, Git blob hashes and comparison tags for all 15 projects |

## Key decisions

- Build the proxy around asyncio with bounded, authenticated listeners. Keep SSH, verified TLS, framed WebSockets and direct UDP as separate transport capabilities.
- Maintain one recovery supervisor per route group. A network interruption can trigger a retry. A failed trust check blocks the route until corrected. A tunnel-only route must never silently fall back to direct access.
- Run cellular diagnostics on the connected host when its OS exposes them. A working hotspot does not establish access to the phone's eSIM profiles.
- Keep profile operations optional, explicit and local to a supported authorized device. Do not use profile switching as a reconnect mechanism.
- Test each protocol, platform and provider combination before listing it as supported. Loop eSIM, physical SIM and 3G/4G/5G field compatibility remain unverified.

## First planned implementation

Phase 2 begins with configuration validation, two loopback TCP listeners, a controlled echo target, destination policy and clean shutdown. The first test must prove both successful forwarding and denied access, then release all sockets so the same ports can be reused.

## Authorized use

Use only networks, subscriptions, profiles and servers you own or have permission to use. The project excludes carrier billing or subscription bypass and public open proxies. No upstream source or binary has been bundled. Project licensing remains an owner decision.
