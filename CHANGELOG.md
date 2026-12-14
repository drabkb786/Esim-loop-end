# Changelog

## 0.5.0rc1 · 14 December 2026

This release candidate is for authorized evaluation. The original work is proprietary and all rights are reserved.

- Relay shutdown starts closing both sockets before waiting for either side. This prevents a cancellation during cleanup from stranding the accepted connection.
- A client cancelled before its session begins releases the accepted socket and handshake slot immediately.
- SSH health probes have a separate channel budget. The configured channel limit now counts client work alone.
- Outbound TLS enforces strict chain validation. Ambient key logging is disabled, including when the calling shell sets `SSLKEYLOGFILE`.
- An idle SOCKS5 UDP association releases its control connection and port after the configured idle interval without active flows.
- A delayed reply can finish after a client half-close. A separate drain timeout counter records when the remaining direction reaches its deadline.
- The installer and container build verify runtime wheel hashes. Distribution checks cover the source archive, installed wheel, dashboard assets, dependency inventory and SHA-256 checksums.
- The release includes isolated recovery, concurrency and mixed workload tests. Live carrier behavior, radio handovers and an eight-hour soak remain unverified.

### Upgrade considerations

Back up the configuration and keep the previous wheel and service unit. Review private CA certificates for correct key usage, issuer identifiers and constraints. Correct invalid certificates before upgrading. Do not disable trust checks. An SSH gateway may need capacity for one health channel in addition to the configured client channels. A client must open a new stream after interruption.

See the deployment guide and Phase 5 report in the source archive for installation, rollback and the limits of the lab evidence.

## Earlier development

The previous phases introduced the allowlisted proxy engine, supervised connections and backup routes, a local dashboard, device adapters, a systemd service and container deployment. The phase reports record their original test coverage.
