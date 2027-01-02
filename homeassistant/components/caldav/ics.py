"""Read the events of a calendar object with ical."""

from dataclasses import replace
from datetime import datetime, timedelta
import re

from caldav.calendarobjectresource import CalendarObjectResource
from ical.calendar import Calendar
from ical.calendar_stream import IcsCalendarStream
from ical.compat import CompatOptions, enable_compat_mode, with_compat_options
from ical.event import Event, EventStatus
from ical.exceptions import CalendarError
from ical.types.recur import RecurrenceId
from ical.tzif.timezoneinfo import available_timezones
import icalendar

from homeassistant.components.calendar import CalendarEvent, CalendarEventStatus
from homeassistant.exceptions import HomeAssistantError
from homeassistant.util import dt as dt_util

# For events without an end, as in local_calendar
DEFAULT_DURATION = timedelta(minutes=30)

FOLDS = re.compile(r"(?<![\r\n])(?:\r?\n)+[ \t]")

ALARMS = re.compile(
    r"^BEGIN:VALARM\s++(?:(?!(?:BEGIN|END):VALARM)[^\n]*\n)*+END:VALARM\s+",
    re.IGNORECASE | re.MULTILINE,
)

TIME_ZONES = re.compile(
    r"^BEGIN:VTIMEZONE\s++(?>(?:(?!BEGIN:|END:)[^\n]*\n)*?"
    r'TZID(?:;(?:"[^"\n]*"|[^":\n])*)?:([^\r\n]*))'
    r"(?:(?!(?:BEGIN|END):VTIMEZONE)[^\n]*\n)*+END:VTIMEZONE\s+",
    re.IGNORECASE | re.MULTILINE,
)

# The properties that place an event in time or that Home Assistant shows, and the
# PRODID, from which ical knows what to correct
PROPERTIES = {
    "PRODID",
    "X-WR-TIMEZONE",
    "UID",
    "DTSTART",
    "DTEND",
    "DURATION",
    "RRULE",
    "RDATE",
    "EXDATE",
    "RECURRENCE-ID",
    "SUMMARY",
    "DESCRIPTION",
    "LOCATION",
    "STATUS",
}


def get_events(
    resource: CalendarObjectResource, start: datetime, end: datetime
) -> list[CalendarEvent]:
    """Return the events of a calendar object in a time range, with series expanded."""
    # ical ignores earlier rules of a Windows time zone that the object defines
    known_time_zones = available_timezones(include_extended=True)
    ics = TIME_ZONES.sub(
        lambda match: "" if match[1] in known_time_zones else match[0],
        FOLDS.sub("", resource.data),
    )
    try:
        calendar = _parse(ics)
    except CalendarError, TypeError:
        calendar = _parse(_reduce(ics))
    all_day_series = {
        event.uid
        for event in calendar.events
        if not event.recurrence_id and not isinstance(event.dtstart, datetime)
    }
    for event in calendar.events:
        _prepare_event(event, event.uid in all_day_series)
    timeline = calendar.timeline_tz(dt_util.get_default_time_zone())
    return [
        _get_calendar_event(event)
        for event in timeline.overlapping(start, end)
        if event.status != EventStatus.CANCELLED
    ]


def _parse(ics: str) -> Calendar:
    """Parse a calendar object."""
    with (
        enable_compat_mode(ics) as compat_ics,
        with_compat_options(CompatOptions(allow_invalid_timezones=True)),
    ):
        return IcsCalendarStream.calendar_from_ics(compat_ics)


def _reduce(ics: str) -> str:
    """Drop what isn't needed, as ical rejects an event for any invalid property."""
    # icalendar rejects the whole object for an invalid alarm
    calendar = icalendar.Calendar.from_ical(ALARMS.sub("", ics))
    events = calendar.walk("VEVENT")
    for component in (calendar, *events):
        for name, value in list(component.items()):
            values = value if isinstance(value, list) else [value]
            values = [value for value in values if value.to_ical()]
            if name not in PROPERTIES or not values:
                del component[name]
            elif name in ("EXDATE", "RDATE"):
                component[name] = values
            else:
                component[name] = values[0]
    for event in events:
        if str(event.get("STATUS", "")).upper() not in EventStatus:
            event.pop("STATUS", None)
        rrule = event.get("RRULE")
        if isinstance(rrule, icalendar.vRecur) and rrule.get("COUNT") == [-1]:
            # Confluence writes this for a rule without a count
            del rrule["COUNT"]
    return calendar.to_ical().decode()


def _prepare_event(event: Event, is_all_day_series: bool) -> None:
    """Correct what ical would expand wrongly or leave out."""
    if event.recurrence_id:
        # Apple copies the rule of the series to a changed occurrence, which ical
        # only ignores while the series is in the same object and continues
        event.rrule = None
        event.rdate = []
        if is_all_day_series:
            # SOGo adds a time to the date
            event.recurrence_id = RecurrenceId(
                event.recurrence_id[:8], range=event.recurrence_id.range
            )
    if (
        event.rrule
        and event.dtstart
        and not (event.rrule.until and event.rrule.until < event.dtstart)
    ):
        # ical leaves out DTSTART when the rule doesn't match it, a case that
        # RFC 5545 3.8.5.3 doesn't define
        event.rdate = [event.dtstart, *event.rdate]
    if (
        event.dtstart
        # computed_duration ignores a clock change for an event without a time zone
        and event.timespan_of(dt_util.get_default_time_zone()).duration <= timedelta()
    ):
        event.dtend = None
        # Without a duration, an all-day event lasts a day
        event.duration = (
            DEFAULT_DURATION if isinstance(event.dtstart, datetime) else None
        )


def _get_calendar_event(event: Event) -> CalendarEvent:
    """Return a CalendarEvent from an ical event."""
    start, end = event.start, event.end
    if isinstance(start, datetime):
        # event.end ignores a clock change for a duration without a time zone
        timespan = event.timespan_of(dt_util.get_default_time_zone())
        # as_local doesn't change a local time the clocks skip, so convert it to UTC
        start = dt_util.as_local(dt_util.as_utc(timespan.start))
        end = dt_util.as_local(dt_util.as_utc(timespan.end))
        if end < start:
            # Possible when clocks fall back, and CalendarEvent rejects it
            end = start + DEFAULT_DURATION
    calendar_event = CalendarEvent(
        summary=event.summary or "",
        start=start,
        end=end,
        location=event.location,
        description=event.description,
        uid=event.uid,
        recurrence_id=event.recurrence_id,
        status=CalendarEventStatus(event.status.value.lower())
        if event.status
        else None,
    )
    if event.rrule is None:
        return calendar_event
    rrule = event.rrule.as_rrule_str()
    try:
        return replace(calendar_event, rrule=rrule)
    except HomeAssistantError:
        # Home Assistant doesn't support every rule, such as FREQ=HOURLY
        return calendar_event
