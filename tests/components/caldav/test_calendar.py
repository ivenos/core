"""The tests for the webdav calendar component."""

import asyncio
from collections.abc import Awaitable, Callable
import datetime as dt
from http import HTTPStatus
from typing import Any
from unittest.mock import MagicMock, Mock, patch
import zoneinfo

from caldav.calendarobjectresource import Event
from caldav.elements import ical
from caldav.elements.base import BaseElement
from caldav.lib.error import DAVError
from caldav.lib.http_sync import requests as caldav_requests
from caldav.lib.url import URL
from freezegun.api import FrozenDateTimeFactory
import pytest
from pytest_homeassistant.common import MockConfigEntry
from pytest_homeassistant.typing import ClientSessionGenerator

from homeassistant.components.caldav.api import async_get_calendars
from homeassistant.components.caldav.const import DOMAIN
from homeassistant.components.calendar import (
    DOMAIN as CALENDAR_DOMAIN,
    CalendarEntityFeature,
)
from homeassistant.const import STATE_OFF, STATE_ON, Platform
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er
from homeassistant.setup import async_setup_component
from homeassistant.util import dt as dt_util

EVENTS = [
    """BEGIN:VCALENDAR
VERSION:2.0
PRODID:-//E-Corp.//CalDAV Client//EN
BEGIN:VEVENT
UID:1
DTSTAMP:20171125T000000Z
DTSTART:20171127T170000Z
DTEND:20171127T180000Z
SUMMARY:This is a normal event
LOCATION:Hamburg
DESCRIPTION:Surprisingly rainy
END:VEVENT
END:VCALENDAR
""",
    """BEGIN:VCALENDAR
VERSION:2.0
PRODID:-//Global Dynamics.//CalDAV Client//EN
BEGIN:VEVENT
UID:2
DTSTAMP:20171125T000000Z
DTSTART:20171127T100000Z
DTEND:20171127T110000Z
SUMMARY:This is an offset event !!-02:00
LOCATION:Hamburg
DESCRIPTION:Surprisingly shiny
END:VEVENT
END:VCALENDAR
""",
    """BEGIN:VCALENDAR
VERSION:2.0
PRODID:-//Global Corp.//CalDAV Client//EN
BEGIN:VEVENT
UID:3
DTSTAMP:20171125T000000Z
DTSTART:20171127
DTEND:20171128
SUMMARY:This is an all day event
LOCATION:Hamburg
DESCRIPTION:What a beautiful day
END:VEVENT
END:VCALENDAR
""",
    """BEGIN:VCALENDAR
VERSION:2.0
PRODID:-//Global Corp.//CalDAV Client//EN
BEGIN:VEVENT
UID:4
DTSTAMP:20171125T000000Z
DTSTART:20171127
SUMMARY:This is an event without dtend or duration
LOCATION:Hamburg
DESCRIPTION:What an endless day
END:VEVENT
END:VCALENDAR
""",
    """BEGIN:VCALENDAR
VERSION:2.0
PRODID:-//Global Corp.//CalDAV Client//EN
BEGIN:VEVENT
UID:5
DTSTAMP:20171125T000000Z
DTSTART:20171127
DURATION:PT1H
SUMMARY:This is an event with duration
LOCATION:Hamburg
DESCRIPTION:What a day
END:VEVENT
END:VCALENDAR
""",
    """BEGIN:VCALENDAR
VERSION:2.0
PRODID:-//Global Corp.//CalDAV Client//EN
BEGIN:VEVENT
UID:6
DTSTAMP:20171125T000000Z
DTSTART:20171127T100000Z
DURATION:PT1H
SUMMARY:This is an event with duration
LOCATION:Hamburg
DESCRIPTION:What a day
END:VEVENT
END:VCALENDAR
""",
    """BEGIN:VCALENDAR
VERSION:2.0
PRODID:-//Global Corp.//CalDAV Client//EN
BEGIN:VEVENT
UID:7
DTSTART;TZID=America/Los_Angeles:20171127T083000
DTSTAMP:20180301T020053Z
DTEND;TZID=America/Los_Angeles:20171127T093000
SUMMARY:Enjoy the sun
LOCATION:San Francisco
DESCRIPTION:Sunny day
END:VEVENT
END:VCALENDAR
""",
    """BEGIN:VCALENDAR
VERSION:2.0
PRODID:-//Global Corp.//CalDAV Client//EN
BEGIN:VEVENT
UID:8
DTSTART:20171127T190000
DTEND:20171127T200000
SUMMARY:This is a floating Event
LOCATION:Hamburg
DESCRIPTION:What a day
END:VEVENT
END:VCALENDAR
""",
    """BEGIN:VCALENDAR
VERSION:2.0
PRODID:-//E-Corp.//CalDAV Client//EN
BEGIN:VEVENT
UID:9
DTSTAMP:20171125T000000Z
DTSTART:20171027T220000Z
DTEND:20171027T223000Z
SUMMARY:This is a recurring event
LOCATION:Hamburg
DESCRIPTION:Every day for a while
RRULE:FREQ=DAILY;UNTIL=20171227T215959
END:VEVENT
END:VCALENDAR
""",
    """BEGIN:VCALENDAR
VERSION:2.0
PRODID:-//E-Corp.//CalDAV Client//EN
BEGIN:VEVENT
UID:10
DTSTAMP:20171125T000000Z
DTSTART:20171027T230000Z
DURATION:PT30M
SUMMARY:This is a recurring event with a duration
LOCATION:Hamburg
DESCRIPTION:Every day for a while as well
RRULE:FREQ=DAILY;UNTIL=20171227T215959
END:VEVENT
END:VCALENDAR
""",
    """BEGIN:VCALENDAR
VERSION:2.0
PRODID:-//E-Corp.//CalDAV Client//EN
BEGIN:VEVENT
UID:11
DTSTAMP:20171125T000000Z
DTSTART:20171027T233000Z
DTEND:20171027T235959Z
SUMMARY:This is a recurring event that has ended
LOCATION:Hamburg
DESCRIPTION:Every day for a while
RRULE:FREQ=DAILY;UNTIL=20171127T225959
END:VEVENT
END:VCALENDAR
""",
    """BEGIN:VCALENDAR
VERSION:2.0
PRODID:-//E-Corp.//CalDAV Client//EN
BEGIN:VEVENT
UID:12
DTSTAMP:20171125T000000Z
DTSTART:20171027T234500Z
DTEND:20171027T235959Z
SUMMARY:This is a recurring event that never ends
LOCATION:Hamburg
DESCRIPTION:Every day forever
RRULE:FREQ=DAILY
END:VEVENT
END:VCALENDAR
""",
    """BEGIN:VCALENDAR
VERSION:2.0
PRODID:-//Global Corp.//CalDAV Client//EN
BEGIN:VEVENT
UID:13
DTSTAMP:20161125T000000Z
DTSTART:20161127
DTEND:20161128
SUMMARY:This is a recurring all day event
LOCATION:Hamburg
DESCRIPTION:Groundhog Day
RRULE:FREQ=DAILY;COUNT=100
END:VEVENT
END:VCALENDAR
""",
    """BEGIN:VCALENDAR
VERSION:2.0
PRODID:-//Global Corp.//CalDAV Client//EN
BEGIN:VEVENT
UID:14
DTSTAMP:20151125T000000Z
DTSTART:20151127T000000Z
DTEND:20151127T003000Z
SUMMARY:This is an hourly recurring event
LOCATION:Hamburg
DESCRIPTION:The bell tolls for thee
RRULE:FREQ=HOURLY;INTERVAL=1;COUNT=12
END:VEVENT
END:VCALENDAR
""",
    """BEGIN:VCALENDAR
VERSION:2.0
PRODID:-//Global Corp.//CalDAV Client//EN
BEGIN:VEVENT
UID:14
DTSTAMP:20151125T000000Z
DTSTART:20151127T000000Z
DTEND:20151127T003000Z
RRULE:FREQ=HOURLY;INTERVAL=1;COUNT=12
END:VEVENT
END:VCALENDAR
""",
    """BEGIN:VCALENDAR
VERSION:2.0
PRODID:-//Global Corp.//CalDAV Client//EN
BEGIN:VTIMEZONE
TZID:Europe/London
BEGIN:STANDARD
DTSTART:19961027T020000
RRULE:FREQ=YEARLY;BYMONTH=10;BYDAY=-1SU
TZNAME:GMT
TZOFFSETFROM:+0100
TZOFFSETTO:+0000
END:STANDARD
BEGIN:DAYLIGHT
DTSTART:19810329T010000
RRULE:FREQ=YEARLY;BYMONTH=3;BYDAY=-1SU
TZNAME:BST
TZOFFSETFROM:+0000
TZOFFSETTO:+0100
END:DAYLIGHT
END:VTIMEZONE
BEGIN:VEVENT
UID:15
DTSTAMP:20221125T000000Z
DTSTART;TZID=Europe/London:20221127T000000
DTEND;TZID=Europe/London:20221127T003000
SUMMARY:Event with a provided Timezone
END:VEVENT
END:VCALENDAR
""",
    """BEGIN:VCALENDAR
VERSION:2.0
PRODID:-//Global Corp.//CalDAV Client//EN
BEGIN:VEVENT
UID:16
DTSTAMP:20171125T000000Z
DTSTART:20171127
DTEND:20171128
SUMMARY:All day event with same start and end
LOCATION:Hamburg
END:VEVENT
END:VCALENDAR
""",
    """BEGIN:VCALENDAR
VERSION:2.0
PRODID:-//Global Corp.//CalDAV Client//EN
BEGIN:VEVENT
UID:17
DTSTAMP:20171125T000000Z
DTSTART:20171127T010000
DTEND:20171127T010000
SUMMARY:Event with no duration
LOCATION:Hamburg
END:VEVENT
END:VCALENDAR
""",
]

CALDAV_CONFIG = {
    "platform": "caldav",
    "url": "http://test.local",
    "custom_calendars": [],
}
UTC = "UTC"
AMERICA_NEW_YORK = "America/New_York"
ASIA_BAGHDAD = "Asia/Baghdad"

TEST_ENTITY = "calendar.example"
CALENDAR_NAME = "Example"


@pytest.fixture
def platforms() -> list[Platform]:
    """Fixture to set up config entry platforms."""
    return [Platform.CALENDAR]


@pytest.fixture(name="tz")
def mock_tz() -> str | None:
    """Fixture to specify the Home Assistant timezone to use during the test."""
    return None


@pytest.fixture(autouse=True)
async def set_tz(hass: HomeAssistant, tz: str | None) -> None:
    """Fixture to set the default TZ to the one requested."""
    if tz is not None:
        await hass.config.async_set_time_zone(tz)


@pytest.fixture(autouse=True)
def mock_http(hass: HomeAssistant) -> None:
    """Mock the http component."""
    hass.http = Mock()


@pytest.fixture(name="calendar_names")
def mock_calendar_names() -> list[str]:
    """Fixture to provide calendars returned by CalDAV client."""
    return ["Example"]


@pytest.fixture(name="calendars")
def mock_calendars(calendar_names: list[str]) -> list[Mock]:
    """Fixture to provide calendars returned by CalDAV client."""
    return [_mock_calendar(name) for name in calendar_names]


@pytest.fixture
def get_api_events(
    hass_client: ClientSessionGenerator,
) -> Callable[[str], Awaitable[dict[str, Any]]]:
    """Fixture to return events for a specific calendar using the API."""

    async def api_call(entity_id: str) -> dict[str, Any]:
        client = await hass_client()
        response = await client.get(
            f"/api/calendars/{entity_id}?start=2017-11-27&end=2017-11-28"
        )
        assert response.status == HTTPStatus.OK
        return await response.json()

    return api_call


def _local_datetime(hours: int, minutes: int) -> dt.datetime:
    """Build a datetime object for testing in the correct timezone."""
    return dt_util.as_local(dt.datetime(2017, 11, 27, hours, minutes, 0))


def _mock_calendar(
    name: str,
    supported_components: list[str] | None = None,
    color: str | Exception | None = None,
) -> Mock:
    calendar = Mock()
    calendar.client = None
    calendar.url = URL("http://test.local/calendar/")
    events = []
    for idx, event in enumerate(EVENTS):
        events.append(Event(None, f"{idx}.ics", event, calendar, str(idx)))
    if supported_components is None:
        supported_components = ["VEVENT"]
    calendar.search = MagicMock(return_value=events)
    calendar.get_display_name = MagicMock(return_value=name)
    calendar.get_supported_components = MagicMock(return_value=supported_components)

    def get_property(prop: BaseElement) -> str | None:
        if prop.tag != ical.CalendarColor.tag:
            return None
        if isinstance(color, Exception):
            raise color
        return color

    calendar.get_property = MagicMock(side_effect=get_property)
    return calendar


async def _get_api_events_for_vevent(
    hass: HomeAssistant,
    hass_client: ClientSessionGenerator,
    vevent: str,
    uid: str,
) -> list[dict[str, Any]]:
    """Set up a calendar holding a single VEVENT and return its events from the API.

    Used by tests that assert on how one specific VEVENT property is parsed,
    which the shared EVENTS series cannot express: it is fixed at 18 entries
    that other tests count on.
    """
    calendar = Mock()
    calendar.client = None
    calendar.url = URL("http://test.local/calendar/")
    calendar.get_display_name = MagicMock(return_value="Example")
    calendar.get_supported_components = MagicMock(return_value=["VEVENT"])
    calendar.search = MagicMock(
        return_value=[Event(None, "0.ics", vevent, calendar, uid)]
    )

    with patch("homeassistant.components.caldav.calendar.DAVClient") as mock_client:
        mock_client.return_value.get_principal.return_value.get_calendars.return_value = [
            calendar
        ]
        assert await async_setup_component(
            hass, "calendar", {"calendar": CALDAV_CONFIG}
        )
        await hass.async_block_till_done()

    client = await hass_client()
    response = await client.get(
        f"/api/calendars/{TEST_ENTITY}?start=2017-11-27&end=2017-11-28"
    )
    assert response.status == HTTPStatus.OK
    return await response.json()


@pytest.fixture(name="config")
def mock_config() -> dict[str, Any]:
    """Fixture to provide calendar configuration.yaml."""
    return {}


@pytest.fixture(name="setup_platform_cb")
async def mock_setup_platform_cb(
    hass: HomeAssistant, config: dict[str, Any]
) -> Callable[[], Awaitable[None]]:
    """Fixture that returns a function to setup the calendar platform."""

    async def _run() -> None:
        assert await async_setup_component(
            hass, "calendar", {"calendar": {**CALDAV_CONFIG, **config}}
        )
        await hass.async_block_till_done()

    return _run


@pytest.mark.parametrize(
    ("calendar_names", "config", "expected_entities"),
    [
        (["First", "Second"], {}, ["calendar.first", "calendar.second"]),
        (
            ["First", "Second"],
            {"calendars": ["none"]},
            [],
        ),
        (["First", "Second"], {"calendars": ["Second"]}, ["calendar.second"]),
        (
            ["First", "Second"],
            {
                "custom_calendars": {
                    "name": "HomeOffice",
                    "calendar": "Second",
                    "search": "HomeOffice",
                },
            },
            ["calendar.second_homeoffice"],
        ),
    ],
    ids=("config", "no_match", "match", "custom"),
)
async def test_setup_component_config(
    hass: HomeAssistant,
    config: dict[str, Any],
    expected_entities: list[str],
    setup_platform_cb: Callable[[], Awaitable[None]],
) -> None:
    """Test setup component with wrong calendar."""
    await setup_platform_cb()

    all_calendar_entities = hass.states.async_entity_ids("calendar")
    # Entities are added after a concurrent first refresh, so order is not
    # guaranteed; assert on the set of created entities instead.
    assert sorted(all_calendar_entities) == sorted(expected_entities)


@pytest.mark.parametrize("tz", [UTC])
@pytest.mark.freeze_time(_local_datetime(17, 45))
async def test_ongoing_event(
    hass: HomeAssistant, setup_platform_cb: Callable[[], Awaitable[None]]
) -> None:
    """Test that the ongoing event is returned."""
    await setup_platform_cb()

    state = hass.states.get(TEST_ENTITY)
    assert state
    assert state.name == CALENDAR_NAME
    assert state.state == STATE_ON
    assert dict(state.attributes) == {
        "friendly_name": CALENDAR_NAME,
        "message": "This is a normal event",
        "all_day": False,
        "offset_reached": False,
        "start_time": "2017-11-27 17:00:00",
        "end_time": "2017-11-27 18:00:00",
        "location": "Hamburg",
        "description": "Surprisingly rainy",
        "supported_features": CalendarEntityFeature.CREATE_EVENT,
    }


@pytest.mark.parametrize("tz", [UTC])
@pytest.mark.freeze_time(_local_datetime(17, 30))
async def test_just_ended_event(
    hass: HomeAssistant, setup_platform_cb: Callable[[], Awaitable[None]]
) -> None:
    """Test that the next ongoing event is returned."""
    await setup_platform_cb()

    state = hass.states.get(TEST_ENTITY)
    assert state
    assert state.name == CALENDAR_NAME
    assert state.state == STATE_ON
    assert dict(state.attributes) == {
        "friendly_name": CALENDAR_NAME,
        "message": "This is a normal event",
        "all_day": False,
        "offset_reached": False,
        "start_time": "2017-11-27 17:00:00",
        "end_time": "2017-11-27 18:00:00",
        "location": "Hamburg",
        "description": "Surprisingly rainy",
        "supported_features": CalendarEntityFeature.CREATE_EVENT,
    }


@pytest.mark.parametrize("tz", [UTC])
@pytest.mark.freeze_time(_local_datetime(17, 00))
async def test_ongoing_event_different_tz(
    hass: HomeAssistant, setup_platform_cb: Callable[[], Awaitable[None]]
) -> None:
    """Test that the ongoing event with another timezone is returned."""
    await setup_platform_cb()

    state = hass.states.get(TEST_ENTITY)
    assert state
    assert state.name == CALENDAR_NAME
    assert state.state == STATE_ON
    assert dict(state.attributes) == {
        "friendly_name": CALENDAR_NAME,
        "message": "Enjoy the sun",
        "all_day": False,
        "offset_reached": False,
        "start_time": "2017-11-27 16:30:00",
        "description": "Sunny day",
        "end_time": "2017-11-27 17:30:00",
        "location": "San Francisco",
        "supported_features": CalendarEntityFeature.CREATE_EVENT,
    }


@pytest.mark.parametrize("tz", [UTC])
@pytest.mark.freeze_time(_local_datetime(19, 10))
async def test_ongoing_floating_event_returned(
    hass: HomeAssistant, setup_platform_cb: Callable[[], Awaitable[None]]
) -> None:
    """Test that floating events without timezones work."""
    await setup_platform_cb()

    state = hass.states.get(TEST_ENTITY)
    assert state
    assert state.name == CALENDAR_NAME
    assert state.state == STATE_ON
    assert dict(state.attributes) == {
        "friendly_name": CALENDAR_NAME,
        "message": "This is a floating Event",
        "all_day": False,
        "offset_reached": False,
        "start_time": "2017-11-27 19:00:00",
        "end_time": "2017-11-27 20:00:00",
        "location": "Hamburg",
        "description": "What a day",
        "supported_features": CalendarEntityFeature.CREATE_EVENT,
    }


@pytest.mark.parametrize("tz", [UTC])
@pytest.mark.freeze_time(_local_datetime(8, 30))
async def test_ongoing_event_with_offset(
    hass: HomeAssistant, setup_platform_cb: Callable[[], Awaitable[None]]
) -> None:
    """Test that the offset is taken into account."""
    await setup_platform_cb()

    state = hass.states.get(TEST_ENTITY)
    assert state
    assert state.name == CALENDAR_NAME
    assert state.state == STATE_OFF
    assert dict(state.attributes) == {
        "friendly_name": CALENDAR_NAME,
        "message": "This is an offset event",
        "all_day": False,
        "offset_reached": True,
        "start_time": "2017-11-27 10:00:00",
        "end_time": "2017-11-27 11:00:00",
        "location": "Hamburg",
        "description": "Surprisingly shiny",
        "supported_features": CalendarEntityFeature.CREATE_EVENT,
    }


@pytest.mark.parametrize(
    ("tz", "config"),
    [
        (
            UTC,
            {
                "custom_calendars": [
                    {
                        "name": CALENDAR_NAME,
                        "calendar": CALENDAR_NAME,
                        "search": "This is a normal event",
                    }
                ]
            },
        )
    ],
)
@pytest.mark.freeze_time(_local_datetime(12, 00))
async def test_matching_filter(
    hass: HomeAssistant, setup_platform_cb: Callable[[], Awaitable[None]]
) -> None:
    """Test that the matching event is returned."""
    await setup_platform_cb()

    state = hass.states.get("calendar.example_example")
    assert state
    assert state.name == CALENDAR_NAME
    assert state.state == STATE_OFF
    assert dict(state.attributes) == {
        "friendly_name": CALENDAR_NAME,
        "message": "This is a normal event",
        "all_day": False,
        "offset_reached": False,
        "start_time": "2017-11-27 17:00:00",
        "end_time": "2017-11-27 18:00:00",
        "location": "Hamburg",
        "description": "Surprisingly rainy",
        "supported_features": CalendarEntityFeature.CREATE_EVENT,
    }


@pytest.mark.parametrize(
    ("tz", "config"),
    [
        (
            UTC,
            {
                "custom_calendars": [
                    {
                        "name": CALENDAR_NAME,
                        "calendar": CALENDAR_NAME,
                        "search": r".*rainy",
                    }
                ]
            },
        )
    ],
)
@pytest.mark.freeze_time(_local_datetime(12, 00))
async def test_matching_filter_real_regexp(
    hass: HomeAssistant, setup_platform_cb: Callable[[], Awaitable[None]]
) -> None:
    """Test that the event matching the regexp is returned."""

    await setup_platform_cb()

    state = hass.states.get("calendar.example_example")
    assert state
    assert state.name == CALENDAR_NAME
    assert state.state == STATE_OFF
    assert dict(state.attributes) == {
        "friendly_name": CALENDAR_NAME,
        "message": "This is a normal event",
        "all_day": False,
        "offset_reached": False,
        "start_time": "2017-11-27 17:00:00",
        "end_time": "2017-11-27 18:00:00",
        "location": "Hamburg",
        "description": "Surprisingly rainy",
        "supported_features": CalendarEntityFeature.CREATE_EVENT,
    }


@pytest.mark.parametrize(
    "config",
    [
        {
            "custom_calendars": [
                {
                    "name": CALENDAR_NAME,
                    "calendar": CALENDAR_NAME,
                    "search": "This is a normal event",
                }
            ]
        }
    ],
)
@pytest.mark.freeze_time(_local_datetime(20, 00))
async def test_filter_matching_past_event(
    hass: HomeAssistant, setup_platform_cb: Callable[[], Awaitable[None]]
) -> None:
    """Test that the matching past event is not returned."""

    await setup_platform_cb()

    state = hass.states.get("calendar.example_example")
    assert state
    assert state.name == CALENDAR_NAME
    assert state.state == "off"
    assert dict(state.attributes) == {
        "friendly_name": CALENDAR_NAME,
        "offset_reached": False,
        "supported_features": CalendarEntityFeature.CREATE_EVENT,
    }


@pytest.mark.parametrize(
    "config",
    [
        {
            "custom_calendars": [
                {
                    "name": CALENDAR_NAME,
                    "calendar": CALENDAR_NAME,
                    "search": "This is a non-existing event",
                }
            ]
        }
    ],
)
@pytest.mark.freeze_time(_local_datetime(12, 00))
async def test_no_result_with_filtering(
    hass: HomeAssistant, setup_platform_cb: Callable[[], Awaitable[None]]
) -> None:
    """Test that nothing is returned since nothing matches."""
    await setup_platform_cb()

    state = hass.states.get("calendar.example_example")
    assert state
    assert state.name == CALENDAR_NAME
    assert state.state == "off"
    assert dict(state.attributes) == {
        "friendly_name": CALENDAR_NAME,
        "offset_reached": False,
        "supported_features": CalendarEntityFeature.CREATE_EVENT,
    }


@pytest.mark.parametrize(
    ("tz", "target_datetime"),
    [
        # Early
        (UTC, dt.datetime(2017, 11, 27, 0, 30)),
        (AMERICA_NEW_YORK, dt.datetime(2017, 11, 27, 0, 30)),
        (ASIA_BAGHDAD, dt.datetime(2017, 11, 27, 0, 30)),
        # Mid
        (UTC, dt.datetime(2017, 11, 27, 12, 30)),
        (AMERICA_NEW_YORK, dt.datetime(2017, 11, 27, 12, 30)),
        (ASIA_BAGHDAD, dt.datetime(2017, 11, 27, 12, 30)),
        # Late
        (UTC, dt.datetime(2017, 11, 27, 23, 30)),
        (AMERICA_NEW_YORK, dt.datetime(2017, 11, 27, 23, 30)),
        (ASIA_BAGHDAD, dt.datetime(2017, 11, 27, 23, 30)),
    ],
)
async def test_all_day_event(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    target_datetime: dt.datetime,
) -> None:
    """Test that the event lasting the whole day is returned.

    Specifically when it's early in the local day.
    """
    freezer.move_to(target_datetime.replace(tzinfo=dt_util.get_default_time_zone()))
    assert await async_setup_component(
        hass,
        "calendar",
        {
            "calendar": {
                **CALDAV_CONFIG,
                "custom_calendars": [
                    {"name": CALENDAR_NAME, "calendar": CALENDAR_NAME, "search": ".*"}
                ],
            }
        },
    )
    await hass.async_block_till_done()

    state = hass.states.get("calendar.example_example")
    assert state
    assert state.name == CALENDAR_NAME
    assert state.state == STATE_ON
    assert dict(state.attributes) == {
        "friendly_name": CALENDAR_NAME,
        "message": "This is an all day event",
        "all_day": True,
        "offset_reached": False,
        "start_time": "2017-11-27 00:00:00",
        "end_time": "2017-11-28 00:00:00",
        "location": "Hamburg",
        "description": "What a beautiful day",
        "supported_features": CalendarEntityFeature.CREATE_EVENT,
    }


@pytest.mark.parametrize("tz", [UTC])
@pytest.mark.freeze_time(_local_datetime(21, 45))
async def test_event_rrule(
    hass: HomeAssistant, setup_platform_cb: Callable[[], Awaitable[None]]
) -> None:
    """Test that the future recurring event is returned."""
    await setup_platform_cb()

    state = hass.states.get(TEST_ENTITY)
    assert state
    assert state.name == CALENDAR_NAME
    assert state.state == STATE_OFF
    assert dict(state.attributes) == {
        "friendly_name": CALENDAR_NAME,
        "message": "This is a recurring event",
        "all_day": False,
        "offset_reached": False,
        "start_time": "2017-11-27 22:00:00",
        "end_time": "2017-11-27 22:30:00",
        "location": "Hamburg",
        "description": "Every day for a while",
        "supported_features": CalendarEntityFeature.CREATE_EVENT,
    }


@pytest.mark.parametrize("tz", [UTC])
@pytest.mark.freeze_time(_local_datetime(22, 15))
async def test_event_rrule_ongoing(
    hass: HomeAssistant, setup_platform_cb: Callable[[], Awaitable[None]]
) -> None:
    """Test that the current recurring event is returned."""
    await setup_platform_cb()

    state = hass.states.get(TEST_ENTITY)
    assert state
    assert state.name == CALENDAR_NAME
    assert state.state == STATE_ON
    assert dict(state.attributes) == {
        "friendly_name": CALENDAR_NAME,
        "message": "This is a recurring event",
        "all_day": False,
        "offset_reached": False,
        "start_time": "2017-11-27 22:00:00",
        "end_time": "2017-11-27 22:30:00",
        "location": "Hamburg",
        "description": "Every day for a while",
        "supported_features": CalendarEntityFeature.CREATE_EVENT,
    }


@pytest.mark.parametrize("tz", [UTC])
@pytest.mark.freeze_time(_local_datetime(22, 45))
async def test_event_rrule_duration(
    hass: HomeAssistant, setup_platform_cb: Callable[[], Awaitable[None]]
) -> None:
    """Test that the future recurring event is returned."""
    await setup_platform_cb()

    state = hass.states.get(TEST_ENTITY)
    assert state
    assert state.name == CALENDAR_NAME
    assert state.state == STATE_OFF
    assert dict(state.attributes) == {
        "friendly_name": CALENDAR_NAME,
        "message": "This is a recurring event with a duration",
        "all_day": False,
        "offset_reached": False,
        "start_time": "2017-11-27 23:00:00",
        "end_time": "2017-11-27 23:30:00",
        "location": "Hamburg",
        "description": "Every day for a while as well",
        "supported_features": CalendarEntityFeature.CREATE_EVENT,
    }


@pytest.mark.parametrize("tz", [UTC])
@pytest.mark.freeze_time(_local_datetime(23, 15))
async def test_event_rrule_duration_ongoing(
    hass: HomeAssistant, setup_platform_cb: Callable[[], Awaitable[None]]
) -> None:
    """Test that the ongoing recurring event is returned."""
    await setup_platform_cb()

    state = hass.states.get(TEST_ENTITY)
    assert state
    assert state.name == CALENDAR_NAME
    assert state.state == STATE_ON
    assert dict(state.attributes) == {
        "friendly_name": CALENDAR_NAME,
        "message": "This is a recurring event with a duration",
        "all_day": False,
        "offset_reached": False,
        "start_time": "2017-11-27 23:00:00",
        "end_time": "2017-11-27 23:30:00",
        "location": "Hamburg",
        "description": "Every day for a while as well",
        "supported_features": CalendarEntityFeature.CREATE_EVENT,
    }


@pytest.mark.parametrize("tz", [UTC])
@pytest.mark.freeze_time(_local_datetime(23, 37))
async def test_event_rrule_endless(
    hass: HomeAssistant, setup_platform_cb: Callable[[], Awaitable[None]]
) -> None:
    """Test that the endless recurring event is returned."""
    await setup_platform_cb()

    state = hass.states.get(TEST_ENTITY)
    assert state
    assert state.name == CALENDAR_NAME
    assert state.state == STATE_OFF
    assert dict(state.attributes) == {
        "friendly_name": CALENDAR_NAME,
        "message": "This is a recurring event that never ends",
        "all_day": False,
        "offset_reached": False,
        "start_time": "2017-11-27 23:45:00",
        "end_time": "2017-11-27 23:59:59",
        "location": "Hamburg",
        "description": "Every day forever",
        "supported_features": CalendarEntityFeature.CREATE_EVENT,
    }


@pytest.mark.parametrize(
    ("tz", "target_datetime"),
    [
        # Early
        (UTC, dt.datetime(2016, 12, 1, 0, 30)),
        (AMERICA_NEW_YORK, dt.datetime(2016, 12, 1, 0, 30)),
        (ASIA_BAGHDAD, dt.datetime(2016, 12, 1, 0, 30)),
        # Mid
        (UTC, dt.datetime(2016, 12, 1, 17, 30)),
        (AMERICA_NEW_YORK, dt.datetime(2016, 12, 1, 17, 30)),
        (ASIA_BAGHDAD, dt.datetime(2016, 12, 1, 17, 30)),
        # Late
        (UTC, dt.datetime(2016, 12, 1, 23, 30)),
        (AMERICA_NEW_YORK, dt.datetime(2016, 12, 1, 23, 30)),
        (ASIA_BAGHDAD, dt.datetime(2016, 12, 1, 23, 30)),
    ],
)
async def test_event_rrule_all_day_early(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    target_datetime: dt.datetime,
) -> None:
    """Test recurring all day event is returned early in the day.

    Verifies it's not returned on the first occurrence.
    """
    freezer.move_to(target_datetime.replace(tzinfo=dt_util.get_default_time_zone()))
    assert await async_setup_component(
        hass,
        "calendar",
        {
            "calendar": {
                **CALDAV_CONFIG,
                "custom_calendars": {
                    "name": CALENDAR_NAME,
                    "calendar": CALENDAR_NAME,
                    "search": ".*",
                },
            },
        },
    )
    await hass.async_block_till_done()

    state = hass.states.get("calendar.example_example")
    assert state
    assert state.name == CALENDAR_NAME
    assert state.state == STATE_ON
    assert dict(state.attributes) == {
        "friendly_name": CALENDAR_NAME,
        "message": "This is a recurring all day event",
        "all_day": True,
        "offset_reached": False,
        "start_time": "2016-12-01 00:00:00",
        "end_time": "2016-12-02 00:00:00",
        "location": "Hamburg",
        "description": "Groundhog Day",
        "supported_features": CalendarEntityFeature.CREATE_EVENT,
    }


@pytest.mark.parametrize("tz", [UTC])
@pytest.mark.freeze_time(dt_util.as_local(dt.datetime(2015, 11, 27, 0, 15)))
async def test_event_rrule_hourly_on_first(
    hass: HomeAssistant, setup_platform_cb: Callable[[], Awaitable[None]]
) -> None:
    """Test that the endless recurring event is returned."""
    await setup_platform_cb()

    state = hass.states.get(TEST_ENTITY)
    assert state
    assert state.name == CALENDAR_NAME
    assert state.state == STATE_ON
    assert dict(state.attributes) == {
        "friendly_name": CALENDAR_NAME,
        "message": "This is an hourly recurring event",
        "all_day": False,
        "offset_reached": False,
        "start_time": "2015-11-27 00:00:00",
        "end_time": "2015-11-27 00:30:00",
        "location": "Hamburg",
        "description": "The bell tolls for thee",
        "supported_features": CalendarEntityFeature.CREATE_EVENT,
    }


@pytest.mark.parametrize("tz", ["UTC"])
@pytest.mark.freeze_time(dt_util.as_local(dt.datetime(2015, 11, 27, 11, 15)))
async def test_event_rrule_hourly_on_last(
    hass: HomeAssistant, setup_platform_cb: Callable[[], Awaitable[None]]
) -> None:
    """Test that the endless recurring event is returned."""
    await setup_platform_cb()

    state = hass.states.get(TEST_ENTITY)
    assert state
    assert state.name == CALENDAR_NAME
    assert state.state == STATE_ON
    assert dict(state.attributes) == {
        "friendly_name": CALENDAR_NAME,
        "message": "This is an hourly recurring event",
        "all_day": False,
        "offset_reached": False,
        "start_time": "2015-11-27 11:00:00",
        "end_time": "2015-11-27 11:30:00",
        "location": "Hamburg",
        "description": "The bell tolls for thee",
        "supported_features": CalendarEntityFeature.CREATE_EVENT,
    }


@pytest.mark.parametrize(
    ("target_datetime"),
    [
        dt.datetime(2015, 11, 27, 0, 45),
        dt.datetime(2015, 11, 27, 11, 45),
        dt.datetime(2015, 11, 27, 12, 15),
    ],
)
async def test_event_rrule_hourly(
    hass: HomeAssistant,
    setup_platform_cb: Callable[[], Awaitable[None]],
    freezer: FrozenDateTimeFactory,
    target_datetime: dt.datetime,
) -> None:
    """Test that the endless recurring event is returned."""
    freezer.move_to(dt_util.as_local(target_datetime))
    await setup_platform_cb()

    state = hass.states.get(TEST_ENTITY)
    assert state
    assert state.name == CALENDAR_NAME
    assert state.state == STATE_OFF


async def test_get_events(
    hass: HomeAssistant,
    get_api_events: Callable[[str], Awaitable[dict[str, Any]]],
    setup_platform_cb: Callable[[], Awaitable[None]],
    calendars: list[Mock],
) -> None:
    """Test that all events are returned on API."""
    await setup_platform_cb()

    events = await get_api_events(TEST_ENTITY)
    assert len(events) == 12
    assert calendars[0].call


@pytest.mark.parametrize(
    "error",
    [
        caldav_requests.exceptions.ConnectionError(),
        caldav_requests.exceptions.Timeout(),
        DAVError(),
    ],
)
async def test_get_events_error(
    hass: HomeAssistant,
    setup_platform_cb: Callable[[], Awaitable[None]],
    calendars: list[Mock],
    error: Exception,
) -> None:
    """Test the get_events action raises HomeAssistantError on a CalDAV error."""
    await setup_platform_cb()

    calendars[0].search.side_effect = error
    with pytest.raises(HomeAssistantError, match="CalDAV fetch error"):
        await hass.services.async_call(
            CALENDAR_DOMAIN,
            "get_events",
            {"start_date_time": "2017-11-27 00:00:00", "duration": {"days": 1}},
            target={"entity_id": TEST_ENTITY},
            blocking=True,
            return_response=True,
        )


@pytest.mark.parametrize(
    "config",
    [
        {
            "custom_calendars": [
                {
                    "name": CALENDAR_NAME,
                    "calendar": CALENDAR_NAME,
                    "search": "This is a normal event",
                }
            ]
        }
    ],
)
async def test_get_events_custom_calendars(
    hass: HomeAssistant,
    get_api_events: Callable[[str], Awaitable[dict[str, Any]]],
    setup_platform_cb: Callable[[], Awaitable[None]],
) -> None:
    """Test that only searched events are returned on API."""
    await setup_platform_cb()

    events = await get_api_events("calendar.example_example")
    assert events == [
        {
            "end": {"dateTime": "2017-11-27T10:00:00-08:00"},
            "start": {"dateTime": "2017-11-27T09:00:00-08:00"},
            "summary": "This is a normal event",
            "location": "Hamburg",
            "description": "Surprisingly rainy",
            "uid": "0",
            "recurrence_id": None,
            "rrule": None,
            "status": None,
        }
    ]


async def test_get_events_with_recurrence_id(
    hass: HomeAssistant,
    hass_client: ClientSessionGenerator,
) -> None:
    """Test that uid and recurrence_id are populated from VEVENT data."""
    vevent_with_recurrence_id = """BEGIN:VCALENDAR
VERSION:2.0
PRODID:-//E-Corp.//CalDAV Client//EN
BEGIN:VEVENT
UID:original-event-uid
RECURRENCE-ID:20171127T170000Z
DTSTAMP:20171125T000000Z
DTSTART:20171127T180000Z
DTEND:20171127T190000Z
SUMMARY:Modified occurrence
LOCATION:Hamburg
DESCRIPTION:This occurrence was moved
END:VEVENT
END:VCALENDAR"""
    events = await _get_api_events_for_vevent(
        hass, hass_client, vevent_with_recurrence_id, "original-event-uid"
    )

    assert len(events) == 1
    assert events[0]["uid"] == "original-event-uid"
    assert events[0]["recurrence_id"] == "20171127T170000Z"
    assert events[0]["summary"] == "Modified occurrence"


ICS_WITH_STATUS = """BEGIN:VCALENDAR
VERSION:2.0
PRODID:-//E-Corp.//CalDAV Client//EN
BEGIN:VEVENT
UID:status-event-uid
DTSTAMP:20171125T000000Z
DTSTART:20171127T170000Z
DTEND:20171127T180000Z
SUMMARY:This is an event with a status
LOCATION:Hamburg
DESCRIPTION:Surprisingly rainy
STATUS:{status}
END:VEVENT
END:VCALENDAR"""


@pytest.mark.parametrize(
    ("status", "expected_status"),
    [
        pytest.param("TENTATIVE", "tentative", id="tentative"),
        pytest.param("CONFIRMED", "confirmed", id="confirmed"),
        pytest.param("Tentative", "tentative", id="mixed_case"),
        pytest.param("X-VENDOR-SPECIFIC", None, id="unsupported_value"),
    ],
)
async def test_get_events_with_status(
    hass: HomeAssistant,
    hass_client: ClientSessionGenerator,
    status: str,
    expected_status: str | None,
) -> None:
    """Test that the rfc5545 STATUS property is populated from VEVENT data."""
    events = await _get_api_events_for_vevent(
        hass, hass_client, ICS_WITH_STATUS.format(status=status), "status-event-uid"
    )

    assert len(events) == 1
    assert events[0]["status"] == expected_status


def _mock_calendar_holding(name: str, vevents: list[str]) -> Mock:
    """Return a mock calendar holding exactly the given VEVENTs."""
    calendar = _mock_calendar(name)
    calendar.search = MagicMock(
        return_value=[
            Event(None, f"{idx}.ics", vevent, calendar)
            for idx, vevent in enumerate(vevents)
        ]
    )
    return calendar


@pytest.mark.parametrize(
    "config",
    [
        {
            "custom_calendars": [
                {"name": CALENDAR_NAME, "calendar": CALENDAR_NAME, "search": ".*"}
            ]
        }
    ],
)
@pytest.mark.parametrize(
    "calendars",
    [
        [
            _mock_calendar_holding(
                CALENDAR_NAME,
                [
                    "BEGIN:VCALENDAR\nVERSION:2.0\nPRODID:-//Test//CalDAV Client//EN\n"
                    "BEGIN:VEVENT\nUID:no-title\nDTSTAMP:20171125T000000Z\n"
                    "DTSTART:20171127T170000Z\nDTEND:20171127T180000Z\n"
                    "END:VEVENT\nEND:VCALENDAR\n"
                ],
            )
        ]
    ],
)
async def test_search_matches_event_without_title(
    get_api_events: Callable[[str], Awaitable[dict[str, Any]]],
    setup_platform_cb: Callable[[], Awaitable[None]],
) -> None:
    """Test a search that accepts empty text returns an event without a title."""
    await setup_platform_cb()

    events = await get_api_events("calendar.example_example")
    assert [event["uid"] for event in events] == ["no-title"]


async def test_cancelled_event_is_not_returned(
    hass: HomeAssistant,
    hass_client: ClientSessionGenerator,
) -> None:
    """Test that an event called off is not returned by the API."""
    events = await _get_api_events_for_vevent(
        hass,
        hass_client,
        ICS_WITH_STATUS.format(status="CANCELLED"),
        "status-event-uid",
    )

    assert events == []


@pytest.mark.parametrize("tz", [UTC])
@pytest.mark.parametrize(
    ("calendars"),
    [[_mock_calendar_holding("Example", [ICS_WITH_STATUS.format(status="CANCELLED")])]],
)
@pytest.mark.freeze_time(_local_datetime(17, 30))
async def test_cancelled_event_is_not_the_ongoing_event(
    hass: HomeAssistant, setup_platform_cb: Callable[[], Awaitable[None]]
) -> None:
    """Test that an event called off does not turn the entity on.

    The event would be ongoing at this time were it not cancelled, so this
    covers the state path rather than the API one.
    """
    await setup_platform_cb()

    state = hass.states.get(TEST_ENTITY)
    assert state
    assert state.state == STATE_OFF


@pytest.mark.parametrize(
    ("calendars"),
    [
        [
            _mock_calendar("Calendar 1", supported_components=["VEVENT"]),
            _mock_calendar("Calendar 2", supported_components=["VEVENT", "VJOURNAL"]),
            _mock_calendar("Calendar 3", supported_components=["VTODO"]),
            _mock_calendar("Calendar 4", supported_components=[]),
        ]
    ],
)
async def test_calendar_components(hass: HomeAssistant) -> None:
    """Test that only calendars that support events are created."""

    assert await async_setup_component(hass, "calendar", {"calendar": CALDAV_CONFIG})
    await hass.async_block_till_done()

    state = hass.states.get("calendar.calendar_1")
    assert state

    state = hass.states.get("calendar.calendar_2")
    assert state

    # No entity created for To-do only component
    state = hass.states.get("calendar.calendar_3")
    assert not state

    # No entity created when no components exist
    state = hass.states.get("calendar.calendar_4")
    assert not state


async def test_calendar_name_resolved_in_executor(
    hass: HomeAssistant, calendars: list[Mock]
) -> None:
    """Test the calendar display name is resolved outside the event loop."""

    def _get_display_name() -> str:
        with pytest.raises(RuntimeError, match="no running event loop"):
            asyncio.get_running_loop()
        return CALENDAR_NAME

    calendars[0].get_display_name.side_effect = _get_display_name
    client = MagicMock()
    client.get_principal().get_calendars.return_value = calendars

    assert await async_get_calendars(hass, client, "VEVENT") == [
        (calendars[0], CALENDAR_NAME)
    ]


@pytest.mark.parametrize("tz", [UTC])
@pytest.mark.freeze_time(_local_datetime(17, 30))
async def test_setup_config_entry(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
) -> None:
    """Test a calendar entity from a config entry."""
    config_entry.add_to_hass(hass)
    await hass.config_entries.async_setup(config_entry.entry_id)

    state = hass.states.get(TEST_ENTITY)
    assert state
    assert state.name == CALENDAR_NAME
    assert state.state == STATE_ON
    assert dict(state.attributes) == {
        "friendly_name": CALENDAR_NAME,
        "message": "This is an all day event",
        "all_day": True,
        "start_time": "2017-11-27 00:00:00",
        "end_time": "2017-11-28 00:00:00",
        "location": "Hamburg",
        "description": "What a beautiful day",
        "supported_features": CalendarEntityFeature.CREATE_EVENT,
    }


@pytest.mark.parametrize(
    ("calendars"),
    [
        [
            _mock_calendar("Calendar 1", supported_components=["VEVENT"]),
            _mock_calendar("Calendar 2", supported_components=["VEVENT", "VJOURNAL"]),
            _mock_calendar("Calendar 3", supported_components=["VTODO"]),
            _mock_calendar("Calendar 4", supported_components=[]),
        ]
    ],
)
async def test_config_entry_supported_components(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
) -> None:
    """Test calendars are only created for VEVENT types.

    This applies when using a config entry.
    """
    config_entry.add_to_hass(hass)
    await hass.config_entries.async_setup(config_entry.entry_id)

    state = hass.states.get("calendar.calendar_1")
    assert state

    state = hass.states.get("calendar.calendar_2")
    assert state

    # No entity created for To-do only component
    state = hass.states.get("calendar.calendar_3")
    assert not state

    # No entity created when no components exist
    state = hass.states.get("calendar.calendar_4")
    assert not state


@pytest.mark.parametrize(
    ("calendars", "expected_colors"),
    [
        pytest.param(
            [_mock_calendar(CALENDAR_NAME, color="#FF0000")],
            {TEST_ENTITY: "#FF0000"},
            id="rgb",
        ),
        pytest.param(
            [_mock_calendar(CALENDAR_NAME, color="#1BADF8FF")],
            {TEST_ENTITY: "#1BADF8"},
            id="alpha",
        ),
        pytest.param(
            [_mock_calendar(CALENDAR_NAME, color="red")],
            {TEST_ENTITY: None},
            id="not_hex",
        ),
        pytest.param(
            [_mock_calendar(CALENDAR_NAME)],
            {TEST_ENTITY: None},
            id="no_color",
        ),
        pytest.param(
            [_mock_calendar(CALENDAR_NAME, color=DAVError())],
            {TEST_ENTITY: None},
            id="dav_error",
        ),
        pytest.param(
            [
                _mock_calendar(
                    CALENDAR_NAME, color=caldav_requests.exceptions.ConnectionError()
                )
            ],
            {TEST_ENTITY: None},
            id="connection_error",
        ),
        pytest.param(
            [_mock_calendar(CALENDAR_NAME, color=caldav_requests.exceptions.Timeout())],
            {TEST_ENTITY: None},
            id="timeout",
        ),
        pytest.param(
            [
                _mock_calendar(
                    CALENDAR_NAME,
                    color=caldav_requests.exceptions.ChunkedEncodingError(),
                )
            ],
            {TEST_ENTITY: None},
            id="chunked_encoding_error",
        ),
        pytest.param(
            [
                _mock_calendar("First", color="#FF0000"),
                _mock_calendar("Second", color="#0000FF"),
            ],
            {"calendar.first": "#FF0000", "calendar.second": "#0000FF"},
            id="several",
        ),
    ],
)
async def test_config_entry_initial_color(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    entity_registry: er.EntityRegistry,
    expected_colors: dict[str, str | None],
) -> None:
    """Test a new calendar entity takes the color its calendar has, if it can."""
    config_entry.add_to_hass(hass)
    await hass.config_entries.async_setup(config_entry.entry_id)

    for entity_id, expected_color in expected_colors.items():
        entity = entity_registry.async_get(entity_id)
        assert entity
        assert entity.options.get(CALENDAR_DOMAIN, {}).get("color") == expected_color


@pytest.mark.parametrize(
    "calendars",
    [
        [
            _mock_calendar("Existing", color="#FF0000"),
            _mock_calendar("New", color="#0000FF"),
        ]
    ],
)
async def test_config_entry_initial_color_existing_entity(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    entity_registry: er.EntityRegistry,
    calendars: list[Mock],
) -> None:
    """Test the color is only read for a calendar that has no entity yet."""
    config_entry.add_to_hass(hass)
    entity_registry.async_get_or_create(
        Platform.CALENDAR,
        DOMAIN,
        f"{config_entry.entry_id}-{calendars[0].id}",
        config_entry=config_entry,
        suggested_object_id="existing",
    )
    await hass.config_entries.async_setup(config_entry.entry_id)

    calendars[0].get_property.assert_not_called()
    entity = entity_registry.async_get("calendar.new")
    assert entity
    assert entity.options.get(CALENDAR_DOMAIN, {}).get("color") == "#0000FF"


async def test_yaml_calendar_skips_color(
    hass: HomeAssistant,
    setup_platform_cb: Callable[[], Awaitable[None]],
    calendars: list[Mock],
) -> None:
    """Test a calendar set up from YAML doesn't read the color, having no unique id."""
    await setup_platform_cb()

    assert hass.states.get(TEST_ENTITY)
    calendars[0].get_property.assert_not_called()


def _ics_event(uid: str, dates: str) -> str:
    """Return a VCALENDAR holding a single VEVENT with the given dates."""
    return (
        "BEGIN:VCALENDAR\nVERSION:2.0\nPRODID:-//Test//CalDAV Client//EN\n"
        f"BEGIN:VEVENT\nUID:{uid}\nDTSTAMP:20240801T000000Z\n{dates}\n"
        f"SUMMARY:{uid}\nEND:VEVENT\nEND:VCALENDAR\n"
    )


@pytest.mark.parametrize("tz", [AMERICA_NEW_YORK])
@pytest.mark.parametrize(
    "calendars",
    [
        [
            _mock_calendar_holding(
                CALENDAR_NAME,
                [
                    _ics_event(
                        "late", "DTSTART:20240829T150000Z\nDTEND:20240829T160000Z"
                    ),
                    _ics_event(
                        "all-day",
                        "DTSTART;VALUE=DATE:20240829\nDTEND;VALUE=DATE:20240830",
                    ),
                    _ics_event(
                        "early", "DTSTART:20240829T120000Z\nDTEND:20240829T130000Z"
                    ),
                ],
            )
        ]
    ],
)
async def test_get_events_sorted(
    hass: HomeAssistant,
    hass_client: ClientSessionGenerator,
    setup_platform_cb: Callable[[], Awaitable[None]],
) -> None:
    """Test events are returned in order, including all-day events."""
    await setup_platform_cb()

    client = await hass_client()
    response = await client.get(
        f"/api/calendars/{TEST_ENTITY}"
        "?start=2024-08-29T00:00:00-04:00&end=2024-08-30T00:00:00-04:00"
    )
    assert response.status == HTTPStatus.OK
    assert [event["summary"] for event in await response.json()] == [
        "all-day",
        "early",
        "late",
    ]


@pytest.mark.parametrize("tz", [AMERICA_NEW_YORK])
@pytest.mark.parametrize(
    "calendars",
    [
        [
            _mock_calendar_holding(
                CALENDAR_NAME,
                [
                    # 01:15 EST, after the clocks fell back
                    _ics_event(
                        "second", "DTSTART:20241103T061500Z\nDTEND:20241103T063000Z"
                    ),
                    # 01:30 EDT, before the clocks fell back
                    _ics_event(
                        "first", "DTSTART:20241103T053000Z\nDTEND:20241103T054500Z"
                    ),
                ],
            )
        ]
    ],
)
async def test_get_events_sorted_dst_fallback(
    hass: HomeAssistant,
    hass_client: ClientSessionGenerator,
    setup_platform_cb: Callable[[], Awaitable[None]],
) -> None:
    """Test events in the repeated hour are returned in chronological order."""
    await setup_platform_cb()

    client = await hass_client()
    response = await client.get(
        f"/api/calendars/{TEST_ENTITY}"
        "?start=2024-11-03T00:00:00-04:00&end=2024-11-04T00:00:00-05:00"
    )
    assert response.status == HTTPStatus.OK
    assert [event["summary"] for event in await response.json()] == [
        "first",
        "second",
    ]


SERIES_START = """DTSTART;TZID=Europe/Berlin:20260908T100000
DTEND;TZID=Europe/Berlin:20260908T110000
"""

MOVED_OCCURRENCE = """BEGIN:VEVENT
UID:series
DTSTAMP:20260901T000000Z
RECURRENCE-ID;TZID=Europe/Berlin:20260915T100000
DTSTART;TZID=Europe/Berlin:20260916T140000
DTEND;TZID=Europe/Berlin:20260916T150000
SUMMARY:Moved
END:VEVENT
"""


def _ics_series(rrule: str, *, extra: str = "", overrides: str = "") -> str:
    """Return a VCALENDAR holding a series, with optional changed occurrences."""
    return (
        "BEGIN:VCALENDAR\nVERSION:2.0\nPRODID:-//Test//CalDAV Client//EN\n"
        f"BEGIN:VEVENT\nUID:series\nDTSTAMP:20260901T000000Z\n{SERIES_START}"
        f"RRULE:{rrule}\nSUMMARY:Weekly\n{extra}END:VEVENT\n"
        f"{overrides}END:VCALENDAR\n"
    )


async def _get_events(
    hass_client: ClientSessionGenerator,
    start: str = "2026-09-01T00:00:00Z",
    end: str = "2026-10-01T00:00:00Z",
) -> list[dict[str, Any]]:
    """Return the events in a time range from the API."""
    client = await hass_client()
    response = await client.get(f"/api/calendars/{TEST_ENTITY}?start={start}&end={end}")
    assert response.status == HTTPStatus.OK
    return await response.json()


@pytest.mark.parametrize("tz", [UTC])
@pytest.mark.parametrize(
    "calendars",
    [
        [
            _mock_calendar_holding(
                CALENDAR_NAME,
                [
                    _ics_event(
                        "First", "DTSTART:20260910T080000Z\nDTEND:20260910T090000Z"
                    ),
                    _ics_event(
                        "Second", "DTSTART:20260910T100000Z\nDTEND:20260910T110000Z"
                    ),
                ],
            )
        ]
    ],
)
async def test_event_ending_during_update(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    calendars: list[Mock],
    setup_platform_cb: Callable[[], Awaitable[None]],
) -> None:
    """Test an event that ends while the events are fetched isn't the next event."""
    events = calendars[0].search.return_value

    def _search(**kwargs: Any) -> list[Event]:
        freezer.move_to("2026-09-10T09:00:00Z")
        return events

    calendars[0].search.side_effect = _search
    freezer.move_to("2026-09-10T08:59:59Z")
    await setup_platform_cb()

    state = hass.states.get(TEST_ENTITY)
    assert state
    assert state.attributes["message"] == "Second"


@pytest.mark.parametrize("tz", [UTC])
@pytest.mark.parametrize(
    "calendars",
    [
        [
            _mock_calendar_holding(
                CALENDAR_NAME,
                [_ics_series("FREQ=WEEKLY;COUNT=3", overrides=MOVED_OCCURRENCE)],
            )
        ]
    ],
)
async def test_get_events_of_series(
    hass_client: ClientSessionGenerator,
    setup_platform_cb: Callable[[], Awaitable[None]],
) -> None:
    """Test the occurrences of a series have the rule and their own recurrence id."""
    await setup_platform_cb()

    assert [
        (
            event["summary"],
            event["start"]["dateTime"],
            event["recurrence_id"],
            event["rrule"],
        )
        for event in await _get_events(hass_client)
    ] == [
        (
            "Weekly",
            "2026-09-08T08:00:00+00:00",
            "20260908T100000",
            "FREQ=WEEKLY;COUNT=3",
        ),
        ("Moved", "2026-09-16T12:00:00+00:00", "20260915T100000", None),
        (
            "Weekly",
            "2026-09-22T08:00:00+00:00",
            "20260922T100000",
            "FREQ=WEEKLY;COUNT=3",
        ),
    ]


@pytest.mark.parametrize("tz", [UTC])
@pytest.mark.parametrize(
    ("calendars", "expected"),
    [
        pytest.param(
            [
                _mock_calendar_holding(
                    CALENDAR_NAME, [_ics_series("FREQ=HOURLY;COUNT=2")]
                )
            ],
            [("Weekly", None), ("Weekly", None)],
            id="unsupported_frequency",
        ),
        pytest.param(
            [
                _mock_calendar_holding(
                    CALENDAR_NAME,
                    [
                        _ics_series(
                            "FREQ=WEEKLY;COUNT=3",
                            extra=(
                                "STATUS:CONFIRMED\nSTATUS:CONFIRMED\n"
                                "EXDATE;TZID=Europe/Berlin:20260922T100000\n"
                                "EXDATE;TZID=Europe/Berlin:20260908T100000\n"
                                "RDATE;TZID=Europe/Berlin:20260910T100000\n"
                                "RDATE;TZID=Europe/Berlin:20260911T100000\n"
                                "RDATE;TZID=Europe/Berlin:20260912T100000\n"
                                "BEGIN:VALARM\nTRIGGER:-PT15M\nEND:VALARM\n"
                            ),
                            overrides=MOVED_OCCURRENCE,
                        )
                    ],
                )
            ],
            [
                ("Weekly", "FREQ=WEEKLY;COUNT=3"),
                ("Weekly", "FREQ=WEEKLY;COUNT=3"),
                ("Weekly", "FREQ=WEEKLY;COUNT=3"),
                ("Moved", None),
            ],
            id="repeated_property_and_invalid_alarm",
        ),
        pytest.param(
            [
                _mock_calendar_holding(
                    CALENDAR_NAME,
                    [_ics_series("FREQ=WEEKLY;UNTIL=20260914T235959Z;COUNT=-1")],
                )
            ],
            [("Weekly", "FREQ=WEEKLY;UNTIL=20260914T235959Z")],
            id="negative_count",
        ),
        pytest.param(
            [
                _mock_calendar_holding(
                    CALENDAR_NAME,
                    [
                        _ics_series("FREQ=WEEKLY;COUNT=1").replace(
                            "SUMMARY:Weekly\n", ""
                        )
                    ],
                )
            ],
            [("", "FREQ=WEEKLY;COUNT=1")],
            id="no_summary",
        ),
        pytest.param(
            [
                _mock_calendar_holding(
                    CALENDAR_NAME,
                    [
                        _ics_series(
                            "FREQ=WEEKLY;COUNT=3",
                            overrides=MOVED_OCCURRENCE.replace(
                                "SUMMARY:Moved", "STATUS:CANCELLED"
                            ),
                        )
                    ],
                )
            ],
            [
                ("Weekly", "FREQ=WEEKLY;COUNT=3"),
                ("Weekly", "FREQ=WEEKLY;COUNT=3"),
            ],
            id="cancelled_occurrence",
        ),
        pytest.param(
            [
                _mock_calendar_holding(
                    CALENDAR_NAME, [_ics_series("FREQ=WEEKLY;COUNT=1;BYDAY=TH")]
                )
            ],
            [
                ("Weekly", "FREQ=WEEKLY;COUNT=1;BYDAY=TH"),
                ("Weekly", "FREQ=WEEKLY;COUNT=1;BYDAY=TH"),
            ],
            id="rule_not_matching_the_start",
        ),
        pytest.param(
            [
                _mock_calendar_holding(
                    CALENDAR_NAME,
                    [
                        "BEGIN:VCALENDAR\nVERSION:2.0\nPRODID:-//Test//EN\n"
                        + MOVED_OCCURRENCE.replace(
                            "SUMMARY",
                            "RRULE:FREQ=WEEKLY\n"
                            "RDATE;TZID=Europe/Berlin:20260918T100000\nSUMMARY",
                        )
                        + "END:VCALENDAR\n"
                    ],
                )
            ],
            [("Moved", None)],
            id="occurrence_with_rule_of_series",
        ),
        pytest.param(
            [
                _mock_calendar_holding(
                    CALENDAR_NAME,
                    [
                        _ics_series(
                            "FREQ=WEEKLY;COUNT=3",
                            overrides=MOVED_OCCURRENCE.replace(
                                "RECURRENCE-ID", "RECURRENCE-ID;RANGE=THISANDFUTURE"
                            ).replace("SUMMARY", "RRULE:FREQ=WEEKLY;COUNT=3\nSUMMARY"),
                        )
                    ],
                )
            ],
            [
                ("Weekly", "FREQ=WEEKLY;COUNT=3"),
                ("Moved", None),
                ("Moved", None),
            ],
            id="this_and_future_occurrences",
        ),
        pytest.param(
            [
                _mock_calendar_holding(
                    CALENDAR_NAME,
                    [
                        _ics_series(
                            "FREQ=WEEKLY;COUNT=2",
                            extra="PRIORITY:high\n",
                            overrides=MOVED_OCCURRENCE.replace(
                                "20260915T100000", "20260915T000000"
                            ),
                        ).replace(
                            "-//Test//CalDAV Client//EN", "Microsoft Exchange Server"
                        )
                    ],
                )
            ],
            [("Weekly", "FREQ=WEEKLY;COUNT=2"), ("Moved", None)],
            id="exchange_recurrence_id",
        ),
        pytest.param(
            [
                _mock_calendar_holding(
                    CALENDAR_NAME,
                    [
                        _ics_series("FREQ=WEEKLY;COUNT=2", overrides=MOVED_OCCURRENCE)
                        .replace(SERIES_START, "DTSTART;VALUE=DATE:20260908\n")
                        .replace(
                            "RECURRENCE-ID;TZID=Europe/Berlin:20260915T100000",
                            "RECURRENCE-ID:20260915T000000Z",
                        )
                    ],
                )
            ],
            [("Weekly", "FREQ=WEEKLY;COUNT=2"), ("Moved", None)],
            id="all_day_series_with_time_in_recurrence_id",
        ),
        pytest.param(
            [
                _mock_calendar_holding(
                    CALENDAR_NAME,
                    [
                        _ics_series("FREQ=WEEKLY;COUNT=3", overrides=MOVED_OCCURRENCE)
                        .replace(SERIES_START, "DTSTART;VALUE=DATE:20260908\n")
                        .replace(
                            "RECURRENCE-ID;TZID=Europe/Berlin:20260915T100000",
                            "RECURRENCE-ID;VALUE=DATE;RANGE=THISANDFUTURE:20260915",
                        )
                    ],
                )
            ],
            [
                ("Weekly", "FREQ=WEEKLY;COUNT=3"),
                ("Moved", None),
                ("Moved", None),
            ],
            id="all_day_series_with_this_and_future_occurrences",
        ),
        pytest.param(
            [
                _mock_calendar_holding(
                    CALENDAR_NAME,
                    [
                        _ics_series(
                            "FREQ=WEEKLY;COUNT=2",
                            overrides=MOVED_OCCURRENCE.replace(
                                "DTSTART;TZID=Europe/Berlin:20260916T140000\n"
                                "DTEND;TZID=Europe/Berlin:20260916T150000\n",
                                "DTSTART;VALUE=DATE:20260916\n",
                            ),
                        )
                    ],
                )
            ],
            [("Weekly", "FREQ=WEEKLY;COUNT=2"), ("Moved", None)],
            id="timed_series_with_all_day_occurrence",
        ),
        pytest.param(
            [
                _mock_calendar_holding(
                    CALENDAR_NAME,
                    [
                        _ics_series(
                            "FREQ=WEEKLY;COUNT=2",
                            overrides=MOVED_OCCURRENCE
                            + "BEGIN:VEVENT\nUID:other\nDTSTAMP:20260901T000000Z\n"
                            "DTSTART;VALUE=DATE:20260920\nSUMMARY:Other\nEND:VEVENT\n",
                        )
                    ],
                )
            ],
            [("Weekly", "FREQ=WEEKLY;COUNT=2"), ("Moved", None), ("Other", None)],
            id="timed_series_with_other_all_day_event",
        ),
        pytest.param(
            [
                _mock_calendar_holding(
                    CALENDAR_NAME,
                    [
                        "BEGIN:VCALENDAR\nVERSION:2.0\nPRODID:-//Test//EN\n"
                        + MOVED_OCCURRENCE.replace("202609", "202509")
                        + MOVED_OCCURRENCE
                        + "END:VCALENDAR\n"
                    ],
                )
            ],
            [("Moved", None)],
            id="occurrences_without_series",
        ),
        pytest.param(
            [
                _mock_calendar_holding(
                    CALENDAR_NAME,
                    [_ics_series("FREQ=WEEKLY;UNTIL=20260907T215959Z")],
                )
            ],
            [],
            id="series_ending_before_its_start",
        ),
        pytest.param(
            [
                _mock_calendar_holding(
                    CALENDAR_NAME,
                    [_ics_series("FREQ=WEEKLY;BYDAY=MO;UNTIL=20260908T080000Z")],
                )
            ],
            [("Weekly", "FREQ=WEEKLY;UNTIL=20260908T080000Z;BYDAY=MO")],
            id="series_ending_at_its_start",
        ),
        pytest.param(
            [
                _mock_calendar_holding(
                    CALENDAR_NAME,
                    [
                        _ics_series(
                            "FREQ=WEEKLY;COUNT=1", extra="STATUS;VALUE=INTEGER:5\n"
                        )
                    ],
                )
            ],
            [("Weekly", "FREQ=WEEKLY;COUNT=1")],
            id="invalid_status_type",
        ),
    ],
)
async def test_get_events_of_unusual_series(
    hass_client: ClientSessionGenerator,
    setup_platform_cb: Callable[[], Awaitable[None]],
    expected: list[tuple[str, str | None]],
) -> None:
    """Test the occurrences and rules returned for less common data."""
    await setup_platform_cb()

    assert [
        (event["summary"], event["rrule"]) for event in await _get_events(hass_client)
    ] == expected


@pytest.mark.parametrize("tz", [UTC])
@pytest.mark.parametrize(
    "calendars",
    [
        pytest.param(
            [
                _mock_calendar_holding(
                    CALENDAR_NAME,
                    [
                        _ics_series(
                            "FREQ=WEEKLY;COUNT=1",
                            extra=(
                                "LOCATION:Hamburg\nDESCRIPTION:Bring a laptop\n"
                                "STATUS:tentative\n"
                            ),
                        ).replace(valid, invalid)
                    ],
                )
            ],
            id=invalid_id,
        )
        for invalid_id, valid, invalid in (
            ("priority", "LOCATION", "PRIORITY:high\nLOCATION"),
            ("url", "LOCATION", "URL;VALUE=PERIOD:http://example.com\nLOCATION"),
            ("dtstamp", "DTSTAMP:20260901T000000Z", "DTSTAMP:"),
            ("empty_exdate", "STATUS", "EXDATE:\nSTATUS"),
            ("empty_line_in_text", "Bring a laptop", "Bring\n\n  a laptop"),
            ("repeated_description", "STATUS", "DESCRIPTION:Other\nSTATUS"),
            ("malformed_line", "STATUS", "not a property\nSTATUS"),
            ("method", "BEGIN:VEVENT", "METHOD:A\nMETHOD:B\nBEGIN:VEVENT"),
            (
                "alarm",
                "END:VEVENT",
                "BEGIN:VALARM\nTRIGGER:foo\nEND:VALARM\nEND:VEVENT",
            ),
            (
                "lower_case_alarm",
                "END:VEVENT",
                "begin:valarm\nTRIGGER:foo\nend:valarm\nEND:VEVENT",
            ),
            (
                "time_zone",
                "BEGIN:VEVENT",
                "BEGIN:VTIMEZONE\nTZID:Europe/Berlin\nBEGIN:STANDARD\n"
                "DTSTART:19701025T030000Z\nTZOFFSETFROM:+0200\nTZOFFSETTO:+0100\n"
                "END:STANDARD\nEND:VTIMEZONE\nBEGIN:VEVENT",
            ),
        )
    ],
)
async def test_get_events_with_invalid_property(
    hass_client: ClientSessionGenerator,
    setup_platform_cb: Callable[[], Awaitable[None]],
) -> None:
    """Test an invalid property that isn't needed doesn't affect the others."""
    await setup_platform_cb()

    assert await _get_events(hass_client) == [
        {
            "start": {"dateTime": "2026-09-08T08:00:00+00:00"},
            "end": {"dateTime": "2026-09-08T09:00:00+00:00"},
            "summary": "Weekly",
            "description": "Bring a laptop",
            "location": "Hamburg",
            "uid": "series",
            "recurrence_id": "20260908T100000",
            "rrule": "FREQ=WEEKLY;COUNT=1",
            "status": "tentative",
        }
    ]


@pytest.mark.parametrize("tz", ["Europe/Berlin"])
@pytest.mark.parametrize(
    ("calendars", "expected"),
    [
        pytest.param(
            [
                _mock_calendar_holding(
                    CALENDAR_NAME, [_ics_event("Event", "DTSTART:20260910T080000Z")]
                )
            ],
            [("2026-09-10T10:00:00+02:00", "2026-09-10T10:30:00+02:00")],
            id="no_end",
        ),
        pytest.param(
            [
                _mock_calendar_holding(
                    CALENDAR_NAME,
                    [_ics_event("Event", "DTSTART:20260910T080000Z\nDURATION:PT0S")],
                )
            ],
            [("2026-09-10T10:00:00+02:00", "2026-09-10T10:30:00+02:00")],
            id="no_duration",
        ),
        pytest.param(
            [
                _mock_calendar_holding(
                    CALENDAR_NAME,
                    [
                        _ics_event(
                            "Event", "DTSTART:20260910T080000Z\nDTEND:20260910T070000Z"
                        )
                    ],
                )
            ],
            [("2026-09-10T10:00:00+02:00", "2026-09-10T10:30:00+02:00")],
            id="end_before_start",
        ),
        pytest.param(
            [
                _mock_calendar_holding(
                    CALENDAR_NAME,
                    [_ics_event("Event", "DTSTART;TZID=Europe/Berlin:20260329T023000")],
                )
            ],
            [("2026-03-29T03:30:00+02:00", "2026-03-29T04:00:00+02:00")],
            id="skipped_hour",
        ),
        pytest.param(
            [
                _mock_calendar_holding(
                    CALENDAR_NAME,
                    [
                        _ics_event(
                            "Event",
                            "DTSTART;TZID=Europe/Berlin:20260329T010000\n"
                            "DTEND;TZID=Europe/Berlin:20260329T023000",
                        )
                    ],
                )
            ],
            [("2026-03-29T01:00:00+01:00", "2026-03-29T03:30:00+02:00")],
            id="end_in_skipped_hour",
        ),
        pytest.param(
            [
                _mock_calendar_holding(
                    CALENDAR_NAME,
                    [
                        _ics_event(
                            "Event", "DTSTART:20261025T003000Z\nDTEND:20261025T011500Z"
                        )
                    ],
                )
            ],
            [("2026-10-25T02:30:00+02:00", "2026-10-25T03:00:00+01:00")],
            id="end_of_daylight_saving_time",
        ),
        pytest.param(
            [
                _mock_calendar_holding(
                    CALENDAR_NAME,
                    [
                        _ics_event(
                            "Event", "DTSTART:20261025T003000Z\nDTEND:20261025T013000Z"
                        )
                    ],
                )
            ],
            [("2026-10-25T02:30:00+02:00", "2026-10-25T02:30:00+01:00")],
            id="repeated_hour",
        ),
        pytest.param(
            [
                _mock_calendar_holding(
                    CALENDAR_NAME,
                    [_ics_event("Event", "DTSTART:20261024T220000\nDURATION:PT8H")],
                )
            ],
            [("2026-10-24T22:00:00+02:00", "2026-10-25T05:00:00+01:00")],
            id="no_time_zone",
        ),
        pytest.param(
            [
                _mock_calendar_holding(
                    CALENDAR_NAME,
                    [
                        _ics_event(
                            "Event",
                            "DTSTART;TZID=Foo/Bar:20260910T100000\nDURATION:PT1H",
                        )
                    ],
                )
            ],
            [("2026-09-10T10:00:00+02:00", "2026-09-10T11:00:00+02:00")],
            id="unknown_time_zone",
        ),
        pytest.param(
            [
                _mock_calendar_holding(
                    CALENDAR_NAME,
                    [
                        _ics_event(
                            "Event",
                            "DTSTART;TZID=Europe/Berlin:20261025T023000\n"
                            "DURATION:PT1H\nRRULE:FREQ=DAILY;COUNT=2",
                        )
                    ],
                )
            ],
            [
                ("2026-10-25T02:30:00+02:00", "2026-10-25T02:30:00+01:00"),
                ("2026-10-26T02:30:00+01:00", "2026-10-26T03:30:00+01:00"),
            ],
            id="series_starting_in_repeated_hour",
        ),
        pytest.param(
            [
                _mock_calendar_holding(
                    CALENDAR_NAME,
                    [
                        _ics_event(
                            "Event",
                            "DTSTART:20260329T023000\nDTEND:20260329T030000\n"
                            "RRULE:FREQ=DAILY;COUNT=2",
                        )
                    ],
                )
            ],
            [
                ("2026-03-29T03:30:00+02:00", "2026-03-29T04:00:00+02:00"),
                ("2026-03-30T02:30:00+02:00", "2026-03-30T03:00:00+02:00"),
            ],
            id="series_starting_in_skipped_hour",
        ),
        pytest.param(
            [
                _mock_calendar_holding(
                    CALENDAR_NAME,
                    [
                        _ics_event(
                            "Event",
                            "DTSTART:20260910T080000Z\nDURATION:PT1H\nRRULE:",
                        )
                    ],
                )
            ],
            [("2026-09-10T10:00:00+02:00", "2026-09-10T11:00:00+02:00")],
            id="empty_rule",
        ),
    ],
)
async def test_get_events_start_and_end(
    hass_client: ClientSessionGenerator,
    setup_platform_cb: Callable[[], Awaitable[None]],
    expected: list[tuple[str, str]],
) -> None:
    """Test the local start and end of an event."""
    await setup_platform_cb()

    events = await _get_events(
        hass_client, "2026-03-01T00:00:00Z", "2026-11-01T00:00:00Z"
    )
    assert [
        (event["start"]["dateTime"], event["end"]["dateTime"]) for event in events
    ] == expected


@pytest.mark.parametrize("tz", [UTC])
@pytest.mark.parametrize(
    "calendars",
    [
        [
            _mock_calendar_holding(
                CALENDAR_NAME, [_ics_event("Event", "DTSTART:20260910T080000Z")]
            )
        ]
    ],
)
@pytest.mark.parametrize(
    ("start", "end"),
    [
        pytest.param(
            "2026-09-10T08:15:00Z", "2026-09-10T08:45:00Z", id="starts_after_event"
        ),
        pytest.param("0001-01-01T00:00:00Z", "9999-12-31T00:00:00Z", id="widest_range"),
    ],
)
async def test_get_events_returns_event_without_end(
    hass_client: ClientSessionGenerator,
    setup_platform_cb: Callable[[], Awaitable[None]],
    start: str,
    end: str,
) -> None:
    """Test an event without an end is found in different ranges."""
    await setup_platform_cb()

    events = await _get_events(hass_client, start, end)
    assert [event["summary"] for event in events] == ["Event"]


@pytest.mark.parametrize("tz", [UTC])
@pytest.mark.parametrize(
    "calendars",
    [
        [
            _mock_calendar_holding(
                CALENDAR_NAME,
                [_ics_event("Event", "DTSTART;VALUE=DATE:20260910\nDURATION:P0D")],
            )
        ]
    ],
)
@pytest.mark.parametrize("start", ["2026-09-01T00:00:00Z", "2026-09-10T08:00:00Z"])
async def test_get_events_all_day_without_duration(
    hass_client: ClientSessionGenerator,
    setup_platform_cb: Callable[[], Awaitable[None]],
    start: str,
) -> None:
    """Test an all-day event without a duration lasts a day."""
    await setup_platform_cb()

    events = await _get_events(hass_client, start)
    assert [(event["start"], event["end"]) for event in events] == [
        ({"date": "2026-09-10"}, {"date": "2026-09-11"})
    ]


@pytest.mark.parametrize("tz", [UTC])
@pytest.mark.parametrize(
    "calendars",
    [
        pytest.param(
            [
                _mock_calendar_holding(
                    CALENDAR_NAME,
                    [
                        _ics_event(
                            "Event",
                            "DTSTART;TZID=Central Standard Time (Mexico)"
                            f":20220711T100000\nPRIORITY:{priority}",
                        ).replace(
                            "BEGIN:VEVENT",
                            f"BEGIN:VTIMEZONE\n{time_zone_id}\n"
                            "BEGIN:STANDARD\nDTSTART:16010101T000000\n"
                            "TZOFFSETFROM:-0600\nTZOFFSETTO:-0600\nEND:STANDARD\n"
                            "END:VTIMEZONE\nBEGIN:VEVENT",
                        )
                        for priority in ("5", "high")
                    ],
                )
            ],
            id=param_id,
        )
        for param_id, time_zone_id in (
            ("plain", "TZID:Central Standard Time (Mexico)"),
            ("folded", "TZID:Central Standard\n  Time (Mexico)"),
            ("parameter", 'TZID;X-SOURCE="a:b":Central Standard Time (Mexico)'),
            (
                "not_first",
                "LAST-MODIFIED:20220101T000000Z\nTZID:Central Standard Time (Mexico)",
            ),
        )
    ],
)
async def test_get_events_before_change_of_time_zone(
    hass_client: ClientSessionGenerator,
    setup_platform_cb: Callable[[], Awaitable[None]],
) -> None:
    """Test an event before the time zone it defines stopped changing its clocks."""
    await setup_platform_cb()

    events = await _get_events(
        hass_client, "2022-07-01T00:00:00Z", "2022-08-01T00:00:00Z"
    )
    assert [event["start"]["dateTime"] for event in events] == [
        "2022-07-11T15:00:00+00:00"
    ] * 2


@pytest.mark.parametrize("tz", [UTC])
@pytest.mark.parametrize(
    "calendars",
    [
        pytest.param(
            [
                _mock_calendar_holding(
                    CALENDAR_NAME,
                    [
                        _ics_event(
                            "Event", f"{start}:20260910T080000\nPRIORITY:{priority}"
                        ).replace("BEGIN:VEVENT", f"{time_zone}\nBEGIN:VEVENT")
                        for priority in ("5", "high")
                    ],
                )
            ],
            id=time_zone_id,
        )
        for time_zone_id, start, time_zone in (
            ("calendar", "DTSTART", "X-WR-TIMEZONE:Europe/Berlin"),
            (
                "own_definition",
                "DTSTART;TZID=Custom",
                "BEGIN:VTIMEZONE\nTZID:Custom\nBEGIN:STANDARD\n"
                "DTSTART:19700101T000000\nTZOFFSETFROM:+0200\nTZOFFSETTO:+0200\n"
                "END:STANDARD\nEND:VTIMEZONE",
            ),
            (
                "own_definition_starting_with_known_name",
                'DTSTART;TZID="UTC +02:00"',
                "BEGIN:VTIMEZONE\nTZID:UTC +02:00\nBEGIN:STANDARD\n"
                "DTSTART:19700101T000000\nTZOFFSETFROM:+0200\nTZOFFSETTO:+0200\n"
                "END:STANDARD\nEND:VTIMEZONE",
            ),
        )
    ],
)
async def test_get_events_in_time_zone_of_calendar_object(
    hass_client: ClientSessionGenerator,
    setup_platform_cb: Callable[[], Awaitable[None]],
) -> None:
    """Test an invalid property doesn't affect the time zone of the event."""
    await setup_platform_cb()

    assert [event["start"]["dateTime"] for event in await _get_events(hass_client)] == [
        "2026-09-10T06:00:00+00:00"
    ] * 2


@pytest.mark.parametrize("tz", [UTC])
@pytest.mark.parametrize(
    "calendars",
    [
        pytest.param(
            [
                _mock_calendar_holding(
                    CALENDAR_NAME,
                    [
                        _ics_event("Broken", f"DTSTART:20260910T080000Z\n{broken}"),
                        _ics_event("Other", "DTSTART:20260910T100000Z"),
                    ],
                )
            ],
            id=broken_id,
        )
        for broken_id, broken in (
            ("endless_rule", "RRULE:FREQ=WEEKLY;INTERVAL=0"),
            ("escaped_line_break", "RRULE:FREQ=WEEKLY;\\nCOUNT=2\nPRIORITY:high"),
            ("huge_duration", "DURATION:P9999999D"),
            ("invalid_value_type", "CATEGORIES;VALUE=INTEGER:5"),
            ("long_time_zone_id", f"EXDATE;TZID={'x' * 300}:20260910T080000"),
            (
                "repeated_time_zone_id",
                "PRIORITY:high\nBEGIN:VTIMEZONE\nTZID:Foo\nTZID:Bar\n"
                "BEGIN:STANDARD\nDTSTART:19701025T030000\nTZOFFSETFROM:+0200\n"
                "TZOFFSETTO:+0100\nEND:STANDARD\nEND:VTIMEZONE",
            ),
            ("missing_end", "BEGIN:VALARM"),
        )
    ],
)
async def test_get_events_skips_unreadable_event(
    hass_client: ClientSessionGenerator,
    setup_platform_cb: Callable[[], Awaitable[None]],
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Test an event that can't be read doesn't affect the other events."""
    await setup_platform_cb()

    events = await _get_events(hass_client)
    assert [event["summary"] for event in events] == ["Other"]
    assert f"Skipped event 0.ics in calendar {CALENDAR_NAME}" in caplog.text


@pytest.mark.parametrize("tz", [AMERICA_NEW_YORK])
@pytest.mark.parametrize(
    "calendars",
    [
        [
            _mock_calendar_holding(
                CALENDAR_NAME,
                [
                    _ics_event(day, f"DTSTART;VALUE=DATE:202609{day}")
                    for day in ("09", "10", "11")
                ],
            )
        ]
    ],
)
async def test_get_events_searches_wider_range(
    hass_client: ClientSessionGenerator,
    setup_platform_cb: Callable[[], Awaitable[None]],
    calendars: list[Mock],
) -> None:
    """Test two days are added to the search, but only events in the range are returned."""
    await setup_platform_cb()

    events = await _get_events(
        hass_client, "2026-09-10T04:00:00Z", "2026-09-11T04:00:00Z"
    )
    assert [event["summary"] for event in events] == ["10"]

    search = calendars[0].search.call_args.kwargs
    assert "expand" not in search
    assert search["post_filter"] is False
    assert search["start"].isoformat() == "2026-09-08T00:00:00-04:00"
    assert search["end"].isoformat() == "2026-09-13T00:00:00-04:00"


@pytest.mark.parametrize("tz", ["Pacific/Kiritimati"])
@pytest.mark.parametrize(
    "calendars",
    [
        [
            _mock_calendar_holding(
                CALENDAR_NAME,
                [_ics_event("Event", "DTSTART:20260910T100000\nDURATION:PT30M")],
            )
        ]
    ],
)
async def test_get_events_with_server_in_distant_time_zone(
    hass_client: ClientSessionGenerator,
    setup_platform_cb: Callable[[], Awaitable[None]],
    calendars: list[Mock],
) -> None:
    """Test an event without a time zone that the server places 25 hours later."""
    await setup_platform_cb()
    events = calendars[0].search.return_value
    server_time_zone = zoneinfo.ZoneInfo("Pacific/Pago_Pago")
    server_start = dt.datetime(2026, 9, 10, 10, 0, tzinfo=server_time_zone)
    server_end = dt.datetime(2026, 9, 10, 10, 30, tzinfo=server_time_zone)

    def _search(*, start: dt.datetime, end: dt.datetime, **kwargs: Any) -> list[Event]:
        return events if server_start < end and server_end > start else []

    calendars[0].search.side_effect = _search

    events_in_range = await _get_events(
        hass_client, "2026-09-09T20:00:00Z", "2026-09-09T20:15:00Z"
    )
    assert [event["start"]["dateTime"] for event in events_in_range] == [
        "2026-09-10T10:00:00+14:00"
    ]


@pytest.mark.parametrize("tz", ["Europe/Berlin"])
@pytest.mark.parametrize(
    ("calendars", "expected"),
    [
        pytest.param(
            [_mock_calendar_holding(CALENDAR_NAME, [_ics_series(rrule)])],
            expected,
            id=until_id,
        )
        for until_id, rrule, expected in (
            (
                "date",
                "FREQ=DAILY;BYHOUR=0,10;UNTIL=20260909",
                [
                    "2026-09-08T10:00:00+02:00",
                    "2026-09-09T00:00:00+02:00",
                    "2026-09-09T10:00:00+02:00",
                ],
            ),
            (
                "before_local_start",
                "FREQ=WEEKLY;UNTIL=20260922T090000",
                ["2026-09-08T10:00:00+02:00", "2026-09-15T10:00:00+02:00"],
            ),
            (
                "at_local_start",
                "FREQ=WEEKLY;UNTIL=20260915T100000",
                ["2026-09-08T10:00:00+02:00", "2026-09-15T10:00:00+02:00"],
            ),
        )
    ],
)
async def test_get_events_until_without_time_zone(
    hass_client: ClientSessionGenerator,
    setup_platform_cb: Callable[[], Awaitable[None]],
    expected: list[str],
) -> None:
    """Test a rule that ends on a date or at a time in the time zone of the event."""
    await setup_platform_cb()

    assert [
        event["start"]["dateTime"] for event in await _get_events(hass_client)
    ] == expected


@pytest.mark.parametrize("tz", [UTC])
@pytest.mark.parametrize(
    ("service_data", "expected_ics_fields"),
    [
        # Basic event with all fields
        (
            {
                "summary": "Test Event",
                "start_date_time": "2025-08-06T10:00:00+00:00",
                "end_date_time": "2025-08-06T11:00:00+00:00",
                "description": "Test Description",
                "location": "Test Location",
            },
            {
                "description": "Test Description",
                "dtend": dt.datetime(
                    2025, 8, 6, 11, 0, tzinfo=zoneinfo.ZoneInfo(key="UTC")
                ),
                "dtstart": dt.datetime(
                    2025, 8, 6, 10, 0, tzinfo=zoneinfo.ZoneInfo(key="UTC")
                ),
                "location": "Test Location",
                "summary": "Test Event",
            },
        ),
        # Event with only required fields
        (
            {
                "summary": "Required Only",
                "start_date_time": "2025-08-07T09:00:00+00:00",
                "end_date_time": "2025-08-07T10:00:00+00:00",
            },
            {
                "summary": "Required Only",
                "dtstart": dt.datetime(
                    2025, 8, 7, 9, 0, tzinfo=zoneinfo.ZoneInfo(key="UTC")
                ),
                "dtend": dt.datetime(
                    2025, 8, 7, 10, 0, tzinfo=zoneinfo.ZoneInfo(key="UTC")
                ),
            },
        ),
        # All-day event (date only)
        (
            {
                "summary": "All Day Event",
                "start_date": "2025-08-08",
                "end_date": "2025-08-09",
            },
            {
                "summary": "All Day Event",
                "dtstart": dt.date(2025, 8, 8),
                "dtend": dt.date(2025, 8, 9),
            },
        ),
        # Event with different timezone
        (
            {
                "summary": "Different TZ",
                "start_date_time": "2025-08-07T09:00:00+02:00",
                "end_date_time": "2025-08-07T10:00:00+02:00",
            },
            {
                "summary": "Different TZ",
                "dtstart": dt.datetime(
                    2025, 8, 7, 7, 0, tzinfo=zoneinfo.ZoneInfo(key="UTC")
                ),
                "dtend": dt.datetime(
                    2025, 8, 7, 8, 0, tzinfo=zoneinfo.ZoneInfo(key="UTC")
                ),
            },
        ),
        # Rrule is not supported in API (async_call) calls.
    ],
)
async def test_add_vevent(
    hass: HomeAssistant,
    setup_platform_cb: Callable[[], Awaitable[None]],
    calendars: list[Mock],
    service_data: dict,
    expected_ics_fields: dict,
) -> None:
    """Test adding a VEVENT to the calendar."""
    await setup_platform_cb()

    calendars[0].add_event = MagicMock(return_value=[])
    await hass.services.async_call(
        "calendar",
        "create_event",
        service_data,
        target={"entity_id": TEST_ENTITY},
        blocking=True,
    )
    await hass.async_block_till_done()

    calendars[0].add_event.assert_called_once()
    assert calendars[0].add_event.call_args
    assert calendars[0].add_event.call_args[1] == expected_ics_fields
