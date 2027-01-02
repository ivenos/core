"""Data update coordinator for caldav."""

from dataclasses import replace
from datetime import datetime, timedelta
import logging
import re
from typing import TYPE_CHECKING, cast, override

from caldav.calendarobjectresource import CalendarObjectResource
from caldav.collection import Calendar
from caldav.lib.error import DAVError
from caldav.lib.http_sync import requests as caldav_requests
from ical.exceptions import CalendarError

from homeassistant.components.calendar import CalendarEvent, extract_offset
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator
from homeassistant.util import dt as dt_util

from .ics import get_events

if TYPE_CHECKING:
    from . import CalDavConfigEntry

_LOGGER = logging.getLogger(__name__)

MIN_TIME_BETWEEN_UPDATES = timedelta(minutes=15)
OFFSET = "!!"

# Servers place all-day and floating events in their own time zone, which can be up
# to 26 hours away
SEARCH_MARGIN = timedelta(days=2)


class CalDavUpdateCoordinator(DataUpdateCoordinator[CalendarEvent | None]):
    """Class to utilize the calendar dav client object to get next event."""

    def __init__(
        self,
        hass: HomeAssistant,
        entry: CalDavConfigEntry | None,
        calendar: Calendar,
        calendar_name: str | None,
        days: int,
        include_all_day: bool,
        search: str | None,
    ) -> None:
        """Set up how we are going to search the WebDav calendar."""
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=f"CalDAV {calendar_name}",
            update_interval=MIN_TIME_BETWEEN_UPDATES,
        )
        self.calendar = calendar
        self.calendar_name = calendar_name
        self.days = days
        self.include_all_day = include_all_day
        self.search = search
        self.offset: timedelta | None = None

    async def async_get_events(
        self, hass: HomeAssistant, start_date: datetime, end_date: datetime
    ) -> list[CalendarEvent]:
        """Get all events in a specific time frame."""
        try:
            return await hass.async_add_executor_job(
                self._get_events, start_date, end_date
            )
        except (
            caldav_requests.exceptions.ConnectionError,
            caldav_requests.exceptions.Timeout,
            DAVError,
        ) as err:
            raise HomeAssistantError(f"CalDAV fetch error: {err}") from err

    def _get_events(
        self, start_date: datetime, end_date: datetime
    ) -> list[CalendarEvent]:
        """Fetch and parse events in a specific time frame."""
        resources = cast(
            list[CalendarObjectResource],
            self.calendar.search(
                start=_shift(start_date, -SEARCH_MARGIN),
                end=_shift(end_date, SEARCH_MARGIN),
                event=True,
                # ical does the filtering, and one invalid event makes the filter of
                # caldav fail for all events
                post_filter=False,
            ),
        )
        events: list[CalendarEvent] = []
        for resource in resources:
            try:
                resource_events = get_events(resource, start_date, end_date)
            except (
                AssertionError,
                AttributeError,
                CalendarError,
                HomeAssistantError,
                OSError,
                OverflowError,
                TypeError,
                ValueError,
            ) as err:
                _LOGGER.warning(
                    "Skipped event %s in calendar %s that can't be read: %s",
                    resource.url,
                    self.calendar_name,
                    err,
                )
            else:
                events.extend(
                    event for event in resource_events if self._is_matching(event)
                )

        # Sort by timestamp, as datetimes in the same time zone are compared by
        # wall time, which puts events in the wrong order when clocks fall back
        events.sort(key=lambda event: event.start_datetime_local.timestamp())
        return events

    @override
    async def _async_update_data(self) -> CalendarEvent | None:
        """Get the latest data."""
        start_of_today = dt_util.start_of_local_day()
        start_of_tomorrow = dt_util.start_of_local_day() + timedelta(days=self.days)

        event, offset = await self.hass.async_add_executor_job(
            self._get_next_event, start_of_today, start_of_tomorrow
        )
        self.offset = offset
        return event

    def _get_next_event(
        self, start_of_today: datetime, start_of_tomorrow: datetime
    ) -> tuple[CalendarEvent | None, timedelta | None]:
        """Fetch and parse the next matching event."""
        events = self._get_events(start_of_today, start_of_tomorrow)
        now = dt_util.now()
        for event in events:
            if event.all_day and not self.include_all_day:
                continue
            if event.end_datetime_local <= now:
                continue
            summary, offset = extract_offset(event.summary, OFFSET)
            return replace(event, summary=summary), offset

        _LOGGER.debug("No matching event found for %s", self.calendar_name)
        return None, None

    def _is_matching(self, event: CalendarEvent) -> bool:
        """Return if the event matches the filter criteria."""
        if self.search is None:
            return True
        pattern = re.compile(self.search)
        return any(
            pattern.match(value)
            for value in (event.summary, event.location, event.description)
            if value is not None
        )


def _shift(value: datetime, delta: timedelta) -> datetime:
    """Shift a datetime, leaving it unchanged at the limits of what it can hold."""
    try:
        return value + delta
    except OverflowError:
        return value
