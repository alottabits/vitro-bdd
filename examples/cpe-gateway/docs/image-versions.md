# Container image versions — cpe-gateway

Pinned for the firewall example. Bump intentionally; never as a side-effect.

Tags match `boardfarm-bdd/raikou/docker-compose-openwrt.yaml` (the canonical
physical-RPi testbed). Digests captured 2026-05-18 via
`docker inspect <image> --format '{{index .RepoDigests 0}}'`.

| Component           | Image                                              | Tag    | Digest |
| ------------------- | -------------------------------------------------- | ------ | ------ |
| Router (FRR + NAT)  | `ghcr.io/alottabits/test-components/router`        | v1.2.0 | sha256:cec2514693383784013f8782b1949bfdba7929385f77e06374b9e5e3a2ef91e1 |
| WAN host            | `ghcr.io/alottabits/test-components/wan`           | v1.2.0 | sha256:1023df0f9ccaaf4a077ab302295f09af172deeeaf234c26fa1a22c08b2efc39b |
| LAN host            | `ghcr.io/alottabits/test-components/lan`           | v1.2.0 | sha256:6d84a15035a502cbeddf1db47776d8f714fb147c01a48ec68ad984f79611f3de |
| DHCP / provisioner  | `ghcr.io/alottabits/test-components/dhcp`          | v1.2.0 | sha256:82a0a79d96bff9200bb9cdc75a1104a85ccbd4b227edb87e00825e8397dc8b1d |
| GenieACS            | `ghcr.io/alottabits/test-components/acs`           | v1.2.0 | sha256:83cb8f26559770d32f4c2be283ebdaabce7175526dc1e25f0a1c5b159aebfe7d |
| Mongo (ACS state)   | `mongo`                                            | 4.4    | sha256:4be76f674fc4b27859816811b8baa3c51830eb1dbf4ca81a51e26b79edd662ef |
| Raikou orchestrator | `ghcr.io/ketantewari/raikou/orchestrator`          | v1     | sha256:d718ef8b572585ab0c4fe88169fd3f19a1ec8979cb54a7178a3610b2abec93db |

Voice-side images (`phone`, `sip`) are intentionally excluded — UC-CPE-FW-01..05
have no SIP scope.

## RPi CPE (under test, not containerised)

- **Hardware:** Raspberry Pi 4. See lab hardware inventory.
- **Image:** prplOS 4.0.3 (OpenWrt-based; BusyBox 1.36.1 built 2025-12-23 12:53:03 UTC).
- **Serial console:** `/dev/ttyUSB0` @ 115200, via Silicon Labs CP210x UART Bridge (USB ID `10c4:ea60`).
- **USB-Ethernet adapters** (both Realtek RTL8153, USB ID `0bda:8153`):
  - WAN-side: `enx00e04c5b7570` (MAC `00:e0:4c:5b:75:70`) — host-side parent of OVS bridge `cpe-rtr` (`10.1.1.0/24`).
  - LAN-side: `enx00e04c327b58` (MAC `00:e0:4c:32:7b:58`) — host-side parent of OVS bridge `lan-cpe` (DHCP from RPi).

The dongle-to-bridge mapping mirrors
`boardfarm-bdd/docs/examples/cpe-physical/testbed-topology.md`; do not swap
without also updating Raikou's `config_cpe.json` and the LAN/WAN cable runs.
