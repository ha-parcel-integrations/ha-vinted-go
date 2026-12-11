"""Coordinator for the Vinted Go parcel tracker integration.

Fetches the account's shipments (sent + received), enriches each with its public
timeline for a reliable status + history, and publishes the canonical parcel
lists. Event firing lives here too; the parcel mapping is in :mod:`.parcels`.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
import hashlib
import logging

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util

from .api import VintedGoApiClient, VintedGoApiError, VintedGoAuthError
from .const import (
    CONF_INCLUDE_HISTORY,
    CONTACT_TYPE_RECIPIENT,
    CONTACT_TYPE_SENDER,
    DEFAULT_INCLUDE_HISTORY,
    DOMAIN,
    HOT_INTERVAL_MINUTES,
    HOT_LOOKAHEAD_HOURS,
    MID_INTERVAL_MINUTES,
    QUIET_WINDOW_END_HOUR,
    QUIET_WINDOW_START_HOUR,
    STAGGER_MINUTES,
    STATUS_GROUP_COMPLETED,
    ParcelStatus,
)
from .contents import ContentsStore, normalize_code
from .parcels import (
    apply_delivered_filter,
    normalize_parcel,
    sort_parcels_by_ts,
    warn_unrecognised_contact_type,
)

_LOGGER = logging.getLogger(__name__)


def _stagger_minutes(entry_id: str) -> int:
    """Deterministic per-install offset, stable across restarts."""
    digest = hashlib.sha256(entry_id.encode()).hexdigest()
    return int(digest, 16) % STAGGER_MINUTES


def _in_quiet_window(moment: datetime) -> bool:
    """Whether ``moment`` (local time) falls in the no-polling window."""
    return QUIET_WINDOW_START_HOUR <= moment.hour < QUIET_WINDOW_END_HOUR


def _next_anchor(now: datetime) -> datetime:
    """Return the next of the two daily anchors (00:00 / 06:00 local)."""
    six_today = now.replace(
        hour=QUIET_WINDOW_END_HOUR, minute=0, second=0, microsecond=0
    )
    if now < six_today:
        return six_today
    return (now + timedelta(days=1)).replace(
        hour=QUIET_WINDOW_START_HOUR, minute=0, second=0, microsecond=0
    )


def _is_closed(parcel: dict) -> bool:
    return parcel["raw"].get("status_group") == STATUS_GROUP_COMPLETED


def _hottest_tier_minutes(active_parcels: list[dict], now: datetime) -> int:
    """Tier for the account-based model (Section 2.2).

    Unlike a barcode-based coordinator this never returns ``None`` — a single
    account call already returns the full account state, so the mid-tier
    poll is also the only way to discover a new shipment. ``active_parcels``
    is expected to already be incoming + outgoing, not-yet-delivered.
    """
    for parcel in active_parcels:
        if parcel["status"] != ParcelStatus.OUT_FOR_DELIVERY:
            continue
        planned_from = parcel.get("planned_from")
        if not planned_from:
            return HOT_INTERVAL_MINUTES
        planned_dt = dt_util.parse_datetime(planned_from)
        if planned_dt is None:
            return HOT_INTERVAL_MINUTES
        if dt_util.as_utc(now) >= dt_util.as_utc(planned_dt) - timedelta(
            hours=HOT_LOOKAHEAD_HOURS
        ):
            return HOT_INTERVAL_MINUTES

    return MID_INTERVAL_MINUTES


# Home Assistant floors the loop time when it schedules a refresh, so a poll
# aimed exactly at an anchor can fire up to a second early, land just outside
# the quiet window and reschedule itself for the same anchor in a tight loop.
_ANCHOR_SLACK = timedelta(seconds=2)


def _next_update_interval(now: datetime, tier_minutes: int, entry_id: str) -> timedelta:
    """Turn a tier into the coordinator's next ``update_interval``.

    Clamp the naive next-due time forward to the next anchor whenever it
    would land inside the quiet window — including when ``now`` itself is
    already inside it (an anchor poll computing its own follow-up).
    """
    if _in_quiet_window(now):
        return _next_anchor(now) - now + _ANCHOR_SLACK

    stagger = timedelta(minutes=_stagger_minutes(entry_id))
    candidate = now + timedelta(minutes=tier_minutes) + stagger
    if _in_quiet_window(candidate):
        return _next_anchor(now) - now + _ANCHOR_SLACK
    return candidate - now


class VintedGoCoordinator(DataUpdateCoordinator[list[dict]]):
    """Polls the account and publishes incoming/outgoing parcel lists.

    ``coordinator.data`` is the active **incoming** (received) parcels;
    ``self.delivered`` the delivered incoming ones; ``self.outgoing`` /
    ``self.delivered_outgoing`` the sent ones. The split is Vinted Go's
    ``contact_type`` (``recipient`` → incoming, ``sender`` → outgoing).
    """

    config_entry: ConfigEntry

    def __init__(
        self,
        hass: HomeAssistant,
        client: VintedGoApiClient,
        entry: ConfigEntry,
    ) -> None:
        """Initialise the coordinator."""
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=DOMAIN,
            # Recomputed at the end of every refresh — start on the hot
            # cadence so the first poll after setup happens promptly,
            # whatever it turns out to find.
            update_interval=timedelta(minutes=HOT_INTERVAL_MINUTES),
        )
        self._client = client
        self.contents_store = ContentsStore(hass, entry.entry_id)
        # Every code the account lists, delivered and outgoing ones included:
        # update_contents asks which account a code belongs to.
        self.known_codes: frozenset[str] = frozenset()
        self.delivered: list[dict] = []
        self.outgoing: list[dict] = []
        self.delivered_outgoing: list[dict] = []
        # tracking_code -> (last_tracking_event_at, timeline dict). The timeline
        # is only refetched when the shipment's last event time changes, so a
        # steady list costs one shipments call and no timeline calls.
        self._timeline_cache: dict[str, tuple[str | None, dict | None]] = {}
        # barcode -> last seen ParcelStatus, per direction. ``None`` on the first
        # refresh so events are suppressed for parcels that already existed when
        # the integration started.
        self._known_state: dict[str, ParcelStatus] | None = None
        self._known_outgoing_state: dict[str, ParcelStatus] | None = None
        self._cached_device_id: str | None = None
        self.last_success_time: datetime | None = None
        # Tier last computed by _hottest_tier_minutes — surfaced in
        # diagnostics. None until the first successful refresh.
        self._current_tier_minutes: int | None = None

    def _apply_contents(self, parcel: dict) -> dict:
        """Put the user's own contents text over the carrier's, when there is one."""
        barcode = parcel.get("barcode")
        user_value = self.contents_store.get(barcode) if barcode else None
        if user_value is not None:
            parcel["contents"] = user_value
        return parcel

    @property
    def current_tier_minutes(self) -> int | None:
        """Tier minutes computed on the last refresh (diagnostics only)."""
        return self._current_tier_minutes

    def _device_id(self) -> str | None:
        """Resolve (and cache) this entry's device id for event payloads."""
        if self._cached_device_id is not None:
            return self._cached_device_id
        registry = dr.async_get(self.hass)
        device = next(
            iter(
                dr.async_entries_for_config_entry(registry, self.config_entry.entry_id)
            ),
            None,
        )
        if device is not None:
            self._cached_device_id = device.id
        return self._cached_device_id

    @property
    def _include_history(self) -> bool:
        """Whether the opt-in per-parcel history option is enabled."""
        return bool(
            self.config_entry.options.get(CONF_INCLUDE_HISTORY, DEFAULT_INCLUDE_HISTORY)
        )

    async def _async_update_data(self) -> list[dict]:
        try:
            return await self._async_poll()
        except Exception:
            # The base class keeps the last interval after a failure, which
            # after an overnight poll is the whole quiet window.
            now = dt_util.now()
            self.update_interval = _next_update_interval(
                now,
                _hottest_tier_minutes((self.data or []) + self.outgoing, now),
                self.config_entry.entry_id,
            )
            raise

    async def _async_poll(self) -> list[dict]:
        """Fetch the account's shipments, enrich, split and publish."""
        try:
            shipments = await self._client.async_get_shipments()
        except VintedGoAuthError as err:
            raise ConfigEntryAuthFailed("Vinted Go session expired") from err
        except VintedGoApiError as err:
            raise UpdateFailed(str(err)) from err

        # Enrich each shipment with its timeline (cached by last event time).
        codes_seen: set[str] = set()
        enriched: list[dict] = []
        for shipment in shipments:
            code = shipment.get("tracking_code")
            if not code:
                continue
            codes_seen.add(code)
            enriched.append(await self._enrich(shipment, code))
        # Drop cache entries for shipments no longer on the account.
        self._timeline_cache = {
            code: value
            for code, value in self._timeline_cache.items()
            if code in codes_seen
        }

        include_history = self._include_history
        normalized = [
            self._apply_contents(normalize_parcel(raw, include_history=include_history))
            for raw in enriched
        ]

        self.known_codes = frozenset(
            normalize_code(p["barcode"]) for p in normalized if p.get("barcode")
        )

        incoming = [
            p
            for p in normalized
            if p["raw"].get("contact_type") == CONTACT_TYPE_RECIPIENT
        ]
        outgoing = [
            p for p in normalized if p["raw"].get("contact_type") == CONTACT_TYPE_SENDER
        ]
        for p in normalized:
            contact_type = p["raw"].get("contact_type")
            if contact_type not in (CONTACT_TYPE_RECIPIENT, CONTACT_TYPE_SENDER):
                warn_unrecognised_contact_type(p.get("barcode"), contact_type)

        delivered_in, active_in = self._split_delivered(incoming, "planned_from")
        delivered_out, active_out = self._split_delivered(outgoing, "planned_from")
        self.delivered = apply_delivered_filter(delivered_in, self.config_entry)
        self.delivered_outgoing = apply_delivered_filter(
            delivered_out, self.config_entry
        )
        # Events still see closed parcels, so the hop to problem fires once
        # in the poll where the shipment closes before it leaves the sensors.
        visible_in = [p for p in active_in if not _is_closed(p)]
        self.outgoing = [p for p in active_out if not _is_closed(p)]

        # Events and remembered state cover every parcel; the retention option
        # only limits what the delivered sensor shows.
        combined_in = active_in + delivered_in
        combined_out = active_out + delivered_out
        self._fire_change_events(combined_in)
        self._fire_outgoing_change_events(combined_out)
        self._known_state = self._status_map(combined_in)
        self._known_outgoing_state = self._status_map(combined_out)

        self.last_success_time = datetime.now(UTC)

        now = dt_util.now()
        self._current_tier_minutes = _hottest_tier_minutes(
            visible_in + self.outgoing, now
        )
        self.update_interval = _next_update_interval(
            now, self._current_tier_minutes, self.config_entry.entry_id
        )

        return visible_in

    async def _enrich(self, shipment: dict, code: str) -> dict:
        """Attach the shipment's timeline events, using the cache when fresh."""
        last_at = shipment.get("last_tracking_event_at")
        cached = self._timeline_cache.get(code)
        if cached is not None and cached[0] == last_at:
            timeline = cached[1]
        else:
            timeline = await self._client.async_get_tracking_events(code)
            self._timeline_cache[code] = (last_at, timeline)
        events = timeline.get("tracking_events") if isinstance(timeline, dict) else None
        return {**shipment, "tracking_events": events or []}

    def _split_delivered(
        self, parcels: list[dict], sort_field: str
    ) -> tuple[list[dict], list[dict]]:
        """Return (delivered, active), both sorted."""
        delivered = sort_parcels_by_ts(
            [p for p in parcels if p["delivered"]], "delivered_at", descending=True
        )
        active = sort_parcels_by_ts(
            [p for p in parcels if not p["delivered"]], sort_field
        )
        return delivered, active

    @staticmethod
    def _status_map(parcels: list[dict]) -> dict[str, ParcelStatus]:
        """Map barcode -> status, for the next poll's change detection."""
        return {p["barcode"]: p["status"] for p in parcels if p.get("barcode")}

    def _fire_change_events(self, parcels: list[dict]) -> None:
        """Fire incoming registered / status-changed / delivered events.

        Silent on the very first refresh. There is no
        ``parcel_delivery_time_changed`` — Vinted Go exposes no ETA. The hop
        **to** ``delivered`` fires only ``_parcel_delivered``; a barcode first
        seen already-delivered fires nothing; ``registered`` fires only for a
        new, not-yet-delivered barcode.
        """
        if self._known_state is None:
            return
        device_id = self._device_id()
        for parcel in parcels:
            barcode = parcel.get("barcode")
            if not barcode:
                continue
            new_status = parcel["status"]
            if barcode not in self._known_state:
                if new_status != ParcelStatus.DELIVERED:
                    self.hass.bus.async_fire(
                        f"{DOMAIN}_parcel_registered",
                        {**parcel, "device_id": device_id},
                    )
                continue
            if self._known_state[barcode] != new_status:
                if new_status == ParcelStatus.DELIVERED:
                    self.hass.bus.async_fire(
                        f"{DOMAIN}_parcel_delivered",
                        {**parcel, "device_id": device_id},
                    )
                else:
                    self.hass.bus.async_fire(
                        f"{DOMAIN}_parcel_status_changed",
                        {
                            **parcel,
                            "device_id": device_id,
                            "old_status": self._known_state[barcode],
                            "new_status": new_status,
                        },
                    )

    def _fire_outgoing_change_events(self, parcels: list[dict]) -> None:
        """Fire outgoing status-changed / delivered events.

        No ``registered`` and no delivery-time event for outgoing (deliberate,
        same as the rest of the suite). The hop to ``delivered`` fires only
        ``_outgoing_parcel_delivered``.
        """
        if self._known_outgoing_state is None:
            return
        device_id = self._device_id()
        for parcel in parcels:
            barcode = parcel.get("barcode")
            if not barcode or barcode not in self._known_outgoing_state:
                continue
            new_status = parcel["status"]
            if self._known_outgoing_state[barcode] == new_status:
                continue
            if new_status == ParcelStatus.DELIVERED:
                self.hass.bus.async_fire(
                    f"{DOMAIN}_outgoing_parcel_delivered",
                    {**parcel, "device_id": device_id},
                )
            else:
                self.hass.bus.async_fire(
                    f"{DOMAIN}_outgoing_parcel_status_changed",
                    {
                        **parcel,
                        "device_id": device_id,
                        "old_status": self._known_outgoing_state[barcode],
                        "new_status": new_status,
                    },
                )
