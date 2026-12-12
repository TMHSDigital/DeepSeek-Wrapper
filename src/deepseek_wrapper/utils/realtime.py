import datetime
import time
import json
import pytz

def get_realtime_info():
    """Get real-time information as a JSON string that can be included in system prompts.
    
    Returns:
        str: JSON string with current date, time, and other real-time information
    """
    now = datetime.datetime.now()
    utc_now = datetime.datetime.now(pytz.UTC)
    
    # Get various time formats
    date_formats = {
        "iso": now.isoformat(),
        "date": now.strftime("%Y-%m-%d"),
        "time": now.strftime("%H:%M:%S"),
        "day_of_week": now.strftime("%A"),
        "month": now.strftime("%B"),
        "year": now.strftime("%Y"),
        "unix_timestamp": int(time.time()),
        "utc": utc_now.strftime("%Y-%m-%d %H:%M:%S UTC")
    }
    
    # Format some common date notations
    common_formats = {
        "us_date": now.strftime("%m/%d/%Y"),
        "eu_date": now.strftime("%d/%m/%Y"),
        "short_date": now.strftime("%b %d, %Y"),
        "long_date": now.strftime("%B %d, %Y"),
        "time_12h": now.strftime("%I:%M %p"),
        "time_24h": now.strftime("%H:%M"),
        "day_and_date": now.strftime("%A, %B %d, %Y"),
    }
    
    # Combine all information
    realtime_info = {
        "current_datetime": date_formats,
        "formatted": common_formats,
    }
    
    return json.dumps(realtime_info, indent=2)


def get_date_context(now=None, user_tz=None):
    """Return today's date and a time zone for a system prompt.

    With ``user_tz`` (an IANA name such as "Europe/Berlin", from the reader's
    browser) the date is the reader's; otherwise it is the server's. It
    changes once a day, unlike get_realtime_info(), so a system prompt that
    includes it keeps the same prefix across requests and DeepSeek's context
    caching can apply. The exact time is available from the date_time tool.
    """
    zone = None
    if user_tz:
        try:
            zone = pytz.timezone(user_tz)
        except pytz.UnknownTimeZoneError:
            zone = None
    if zone is not None:
        now = now.astimezone(zone) if now else datetime.datetime.now(zone)
    else:
        now = (now or datetime.datetime.now().astimezone())
    offset = now.strftime("%z")
    offset = f"{offset[:3]}:{offset[3:]}" if offset else "+00:00"
    if zone is not None:
        return (
            f"Today is {now.strftime('%A, %B %d, %Y')} "
            f"(the user's time zone: {user_tz}, UTC{offset}). "
            f"For the exact current time, use the date_time tool with timezone '{user_tz}'."
        )
    return (
        f"Today is {now.strftime('%A, %B %d, %Y')} "
        f"(server time zone: {now.tzname() or 'unknown'}, UTC{offset}). "
        "For the exact current time, use the date_time tool."
    )
