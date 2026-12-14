# Third-party dependency register

This checkout contains an independent engine and tests. It does not bundle the reference repositories, library source trees, SSH binaries, keys or certificates. Install dependencies separately. Preserve applicable notices and source obligations when preparing distributions that include them.

| Dependency | Role | Upstream notices |
|---|---|---|
| h11 0.16.0 | HTTP/1.1 framing | [MIT · Nathaniel J. Smith and other contributors](https://github.com/python-hyper/h11/blob/v0.16.0/LICENSE.txt) |
| psutil 7.2.2 | Host network interfaces and lab process measurements | [BSD-3-Clause · Giampaolo Rodola and contributors](https://github.com/giampaolo/psutil/blob/9eea97dd6f1d16ea33f5144c8925f1ce7a0688e1/LICENSE) |
| AsyncSSH 2.24.2 | Optional SSH client | [Copyright and licensing terms · Ron Frederick and others](https://github.com/ronf/asyncssh/blob/v2.24.2/COPYRIGHT), [EPL-2.0](https://github.com/ronf/asyncssh/blob/v2.24.2/LICENSE) with secondary-license conditions |
| websockets 17.4 | Optional WS and WSS | [BSD-3-Clause · Aymeric Augustin and contributors](https://github.com/python-websockets/websockets/blob/17.4/LICENSE) |
| cryptography | AsyncSSH dependency, local certificate fixtures | [Project licenses](https://github.com/pyca/cryptography/blob/main/LICENSE) |
| aiohttp 3.14.5 | Optional local HTTP console | [Apache-2.0](https://github.com/aio-libs/aiohttp/blob/v3.14.5/LICENSE.txt) and [vendored llhttp MIT](https://github.com/nodejs/llhttp/blob/main/LICENSE) |
| ModemManager and lpac | Optional external device commands, installed separately | [ModemManager](https://gitlab.freedesktop.org/mobile-broadband/ModemManager), [lpac licensing](https://github.com/estkme-group/lpac/blob/main/REUSE.toml) |
| Playwright 1.62.0 | Browser automation in CI | [Apache-2.0](https://github.com/microsoft/playwright-python/blob/main/LICENSE) |
| OpenSSH and curl | Independent test programs supplied by the OS | [OpenSSH notices](https://www.openssh.com/license.html), [curl license](https://curl.se/docs/copyright.html) |

The [runtime lock](requirements.txt) also includes aiohappyeyeballs, aiosignal, attrs, cffi, frozenlist, idna, multidict, propcache, pycparser, typing-extensions and yarl. The candidate wheel and source archive contain no copies of these packages. Installations retain the metadata and notices supplied by the package publishers. The separate CycloneDX inventory records the exact runtime versions.

The [Phase 1 register](docs/DEPENDENCIES.md) distinguishes technical references from runtime dependencies. The [project license](LICENSE) applies only to original work. Retain the corresponding dependency notices when distributing bundled installations.
