# Vinted Go Parcel Tracker

<!-- ha-marketplace:exclude-start -->
[![Release](https://img.shields.io/github/v/release/ha-parcel-integrations/ha-vinted-go.svg)](https://github.com/ha-parcel-integrations/ha-vinted-go/releases)
[![Downloads](https://img.shields.io/github/downloads/ha-parcel-integrations/ha-vinted-go/total.svg)](https://github.com/ha-parcel-integrations/ha-vinted-go/releases)
[![Marketplace](https://img.shields.io/badge/Marketplace-Default-41BDF5.svg)](https://hacs.xyz)
[![License](https://img.shields.io/badge/License-MIT-yellow.svg)](https://opensource.org/licenses/MIT)
<!-- ha-marketplace:exclude-end -->

> 📦 Part of [**ha-parcel-integrations**](https://ha-parcel-integrations.github.io/), a family of package-tracking integrations for Home Assistant that all publish the same parcel format, statuses and events, so they plug into cross-carrier automations and the optional [Parcel Aggregator](https://github.com/ha-parcel-integrations/ha-parcel-aggregator). Browse the other carriers on the website.
>
> 💬 Questions or feedback? Join the discussion on the [Home Assistant community](https://community.home-assistant.io/t/packages-postnl-dhl-nl-dpd-and-gls-parcel-integration/112433/).

A custom Home Assistant integration for your [Vinted Go](https://vintedgo.com) (formerly Homerr) account. Log in once with your e-mail — no password — and it automatically tracks every parcel on your account: the ones you're **receiving** and the ones you **sent**. Vinted Go is a pickup-point carrier across the Netherlands, Belgium, France, Spain and Portugal: parcels are collected from a locker, parcel shop or neighbourhood point.

## Contents

- [Features](#features)
- [Requirements](#requirements)
- [Installation](#installation)
- [Configuration](#configuration)
- [Options](#options)
- [Dynamic polling](#dynamic-polling)
- [Removal](#removal)
- [Sensors](#sensors)
- [Parcel status reference](#parcel-status-reference)
- [Events](#events)
- [Examples](#examples)
- [Debugging](#debugging)
- [Troubleshooting](#troubleshooting)
- [Related integrations](#related-integrations)
- [Disclaimer](#disclaimer)
- [Contributing](#contributing)
- [License](#license)

## Features

- **Automatic import** of every parcel on your Vinted Go account — no manual tracking numbers
- **Both directions**: parcels you're receiving (incoming) and parcels you sent (outgoing), each with its own sensors
- **Passwordless login**: sign in with your e-mail and a verification link — no password stored
- Per-parcel sensor with the canonical status (`registered` / `in_transit` / `at_pickup_point` / `delivered` / …), the carrier's own status text, and a tracking deep-link
- Summary sensors: incoming, outgoing, and recently delivered (both directions)
- Events + device triggers for no-code automations (parcel registered / status changed / delivered, incoming and outgoing)
- Opt-in per-parcel status history
- Manual refresh button and a diagnostic last-update sensor

## Requirements

- A Vinted Go account (the app's e-mail login — no password needed). If you buy or sell on Vinted in the Netherlands, Belgium, France, Spain or Portugal, your parcels are handled by Vinted Go.

<!-- ha-marketplace:exclude-start -->
## Installation

### Marketplace (recommended)

1. Open the Marketplace and search for **Vinted Go**.
2. Install it and restart Home Assistant if it asks you to.

Or click the button below to open it directly in the Marketplace:

[![Open your Home Assistant instance and open a repository inside the Marketplace.](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=ha-parcel-integrations&repository=ha-vinted-go&category=integration)

### Manual

Copy `custom_components/vinted_go` into your `config/custom_components/` folder and restart Home Assistant.
<!-- ha-marketplace:exclude-end -->

## Configuration

[![Open your Home Assistant instance and start setting up a new integration.](https://my.home-assistant.io/badges/config_flow_start.svg)](https://my.home-assistant.io/redirect/config_flow_start/?domain=vinted_go)

Or set it up by hand: add the integration via **Settings → Devices & Services → Add Integration → Vinted Go**, then:

1. **Enter your e-mail address.** Vinted Go sends a verification link to that inbox.
2. **Open the e-mail and paste the verification link** (or just its token) into the next field.

That's it — no password. Your parcels are imported automatically and refreshed on a schedule. The session renews itself silently; you only log in again if it asks you to (a rare **reauth** prompt).

You can add more than one Vinted Go account — repeat the steps with another e-mail address. Each account gets its own device, named **`Vinted Go account`**, and its own sensors. Adding the same account twice is refused.

## Options

Open **Configure** on the integration entry:

| Section | Option | Default | Description |
|---|---|---|---|
| Delivered parcels | Filter by / amount | last 7 days | How long delivered parcels stay visible on the delivered sensors. |
| Parcel history | Include status history | off | Adds a `history` attribute per parcel with each status update. |

Changing an option reloads the integration; there is no restart needed.

## Dynamic polling

Polling isn't a setting here — instead of checking Vinted Go at the same rate
around the clock, the integration adjusts its own cadence to what your parcels
are actually doing:

- **Quiet hours** — no polling between 00:00–06:00 local time, aside from one
  catch-up check at each end of that window (around midnight and around 6
  AM), so an overnight update is never missed.
- **Hot (every 15 minutes)** — while any tracked incoming or outgoing parcel
  is out for delivery. Vinted Go's API never returns an expected delivery
  window, so this kicks in the moment a parcel goes out for delivery, not an
  hour ahead of a known window like some other carriers in this suite.
- **Normal (every 45 minutes)** otherwise — this is also the minimum cadence,
  since it's the only way to discover a new shipment that appears on the
  account without going through Home Assistant. Delivered parcels never
  affect the cadence — only what's still in transit counts.
- A small, fixed per-install offset is added on top, so not every Vinted Go
  installation out there polls at exactly the same second.

Installs that were still on a fixed interval move over automatically —
nothing to change. This is now the polling behaviour across the
parcel-integrations suite, where the cadence is no longer a setting anywhere.

## Removal

Standard HA removal applies: **Settings → Devices & Services → Vinted Go → ⋮ → Delete**. The integration revokes its session with Vinted Go when removed.

## Sensors

| Entity | Description |
|---|---|
| `sensor.vinted_go_account_incoming_parcels` | Active parcels you're receiving; full list under the `parcels` attribute |
| `sensor.vinted_go_account_en_route_to_pickup_point` | Incoming parcels on their way to a pickup point that have not arrived yet |
| `sensor.vinted_go_account_awaiting_pickup` | Incoming parcels that are ready to collect at a pickup point |
| `sensor.vinted_go_account_outgoing_parcels` | Active parcels you sent |
| `sensor.vinted_go_account_delivered_parcels` | Recently received parcels (see the retention option) |
| `sensor.vinted_go_account_delivered_outgoing_parcels` | Recently delivered parcels you sent |
| `sensor.vinted_go_account_parcel_<code>` | One per active parcel (either direction); state is the canonical status, attributes carry the full normalised parcel |
| `sensor.vinted_go_account_last_successful_update` | Diagnostic: when Vinted Go was last polled successfully |

A delivered parcel moves from its per-parcel sensor to the matching delivered sensor automatically. With several accounts, rename the devices to tell them apart. Entities created before 2.0.1 keep their old entity IDs.

A parcel Vinted Go closes without delivering it (disposed, lost, cancelled) disappears from the sensors once the `problem` status-changed event has fired.

A **Refresh** button entity forces an immediate poll, without waiting for the next scheduled interval.

The `vinted_go.update_contents` action sets what is in a parcel, in your own words, for a tracking code (it shows as `contents`, taking over from the item title); leaving the text empty clears it; it also titles the calendar event and shows on the next-delivery sensor. With several accounts it goes to every account that lists the code; name one with the optional `config_entry_id` (needed for a code no account lists yet).

## Parcel status reference

The `status` field is the carrier-agnostic enum shared by the whole integration family:

| Status | Meaning |
|---|---|
| `registered` | Announced / label created |
| `in_transit` | In the sorting network |
| `out_for_delivery` | On its way to the delivery address |
| `at_pickup_point` | Waiting for you at a locker, parcel shop or neighbourhood point |
| `delivered` | Collected / delivered |
| `returning` | Going back to the sender |
| `problem` | Vinted Go reports an exception |
| `unknown` | Not yet scanned, or a status we have not mapped yet |

The carrier's own human-readable text is always available as `raw_status`. Vinted Go exposes no estimated delivery time, so parcels have no delivery window.

## Events

The integration fires these on the event bus (also available as device triggers on the Vinted Go device):

| Event | When |
|---|---|
| `vinted_go_parcel_registered` | A new parcel you're receiving appears |
| `vinted_go_parcel_status_changed` | A received parcel's status changes (`old_status` / `new_status`), except the final hop to delivered |
| `vinted_go_parcel_delivered` | A received parcel is delivered |
| `vinted_go_outgoing_parcel_status_changed` | A sent parcel's status changes |
| `vinted_go_outgoing_parcel_delivered` | A sent parcel is delivered |

Every payload is the full normalised parcel plus the hub's `device_id`. Events are suppressed on the first refresh after start-up. (There is no delivery-time event — Vinted Go exposes no ETA.)

## Examples

Ready-to-paste automations live in [`examples/`](examples/), including notifying when a parcel is ready to collect.

### Community Lovelace cards

Third-party cards that work with this integration's sensors:

- [jonisnet/ha-parcel-card](https://github.com/jonisnet/ha-parcel-card)
- [klaptafel/ha-package-tracker-card](https://github.com/klaptafel/ha-package-tracker-card)

## Debugging

```yaml
logger:
  logs:
    custom_components.vinted_go: debug
```

## Troubleshooting

- **Home Assistant asks me to reconnect Vinted Go** — the login session could not be renewed (e.g. it was revoked). Follow the reauth prompt: enter your e-mail and paste the fresh verification link.
- **A parcel sent abroad stays `in_transit`** — Vinted Go hands cross-border parcels to GLS at its hub and relabels them with a GLS parcel number; after that Vinted Go's own tracking stops updating. The parcel's `url` then points at GLS tracking for the new number. To follow it in Home Assistant, add that number with the [GLS integration](https://github.com/ha-parcel-integrations/ha-gls)'s `gls.track_parcel` action.
- **A parcel shows `unknown`** — Vinted Go has not scanned it yet, or reports a status we do not map. If a status logs "Unrecognised Vinted Go status", please [open an issue](https://github.com/ha-parcel-integrations/ha-vinted-go/issues/new?template=unrecognised_status.yml) with the logged line so the mapping can be extended.

## Related integrations

This integration is part of [**ha-parcel-integrations**](https://ha-parcel-integrations.github.io/) — a family of
parcel-carrier integrations that all publish the same canonical parcel format,
statuses and events.

- [**Parcel Aggregator**](https://github.com/ha-parcel-integrations/ha-parcel-aggregator) rolls every installed carrier
  up into one set of sensors.
- Browse [the organisation](https://ha-parcel-integrations.github.io/) for the current list of supported carriers.

## Disclaimer

This is an independent, community-built project. It is not affiliated with, endorsed by, sponsored by, or supported by Vinted Go, Home Assistant, or any other third party referenced in this project. Please don't contact Vinted Go for support with this integration.

All third-party trademarks, trade names, product names, logos, and other brand assets are the property of their respective owners. References to them are solely to identify the relevant carrier or service and do not imply affiliation, sponsorship, or endorsement. Nothing in this project grants or implies any licence or right to use third-party brand assets.

This integration may rely on public, unofficial, or undocumented carrier interfaces, accessed with your own account or API key where required. These may change or be withdrawn without notice and may be subject to Vinted Go's terms. Data is sent only to Vinted Go's own services or those of its group; this project operates no servers of its own. You are responsible for ensuring that your use complies with applicable law and those terms. Use is at your own risk; see the [licence](LICENSE) for warranty limitations.

This integration uses the same account API as the Vinted Go app, with your own account.

## Contributing

Pull requests and issues are welcome. Please open an issue before submitting a large change.

## License

[MIT](LICENSE)
