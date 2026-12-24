# Security

This project runs code as root on a door intercom and adds a card to every dashboard of a Home Assistant instance, so
security reports are welcome.

## Reporting a problem

Please do **not** open a public issue with details of a weakness.

- Use GitHub's **Report a vulnerability** button on the repository's *Security* tab (private reporting), if it is shown.
- If it is not, open an issue that says only "security report, please tell me a private way to send it", without
  details, and you will get one.

You will get an answer, but this is a one-person hobby project: please allow some days. It is fixed in a new
release; there is no bug bounty.

## What is in scope

The programs in `on-device/`, the tools in `tools/`, the Home Assistant files in `home-assistant/` and
`custom_components/`, the build and the documentation. The vendor firmware of the monitor, Home Assistant, go2rtc and
Mosquitto are not part of this project; problems there go to their authors.

## Hardening guide

What is exposed, what to change and how to check it from another computer: [docs/06-security.md](docs/06-security.md).
Updating an existing installation: [docs/updates/update-security-hardening.md](docs/updates/update-security-hardening.md).

## Supported versions

Only the latest release.
