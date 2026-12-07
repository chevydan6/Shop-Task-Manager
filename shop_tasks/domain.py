from datetime import timezone, datetime

UTC = timezone.utc
OPEN = ("OPEN", "IN_PROGRESS")


def stamp(t):
    return t.astimezone(UTC).isoformat(timespec="microseconds")


def parse(t):
    return datetime.fromisoformat(t)


def required(v):
    if not str(v).strip():
        raise ValueError("Required text is blank")
    if len(str(v)) > 10000:
        raise ValueError("Text exceeds 10,000 characters")
    return str(v).strip()


# Manual categories each represent exactly one occurrence.
MANUAL_CATEGORIES = ("CARRYOVER", "SINGLE_SHIFTER")
CATEGORIES = ("DAILY", "WEEKLY", "MONTHLY", "CARRYOVER", "SINGLE_SHIFTER")


def category_label(value):
    return "SINGLE SHIFTER TASKER" if value == "SINGLE_SHIFTER" else value


def automatic_reset_date(category, start):
    """First repeat from a selected start; monthly uses the original day."""
    from datetime import timedelta
    import calendar

    if category == "DAILY":
        return start + timedelta(days=1)
    if category == "WEEKLY":
        return start + timedelta(days=7)
    if category == "MONTHLY":
        next_month = (start.replace(day=28) + timedelta(days=4)).replace(day=1)
        return next_month.replace(
            day=min(
                start.day, calendar.monthrange(next_month.year, next_month.month)[1]
            )
        )
    return None
