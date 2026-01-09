from datetime import datetime, timezone, timedelta

PH_TZ = timezone(timedelta(hours=8))

def time_ago(timestamp):
    if not timestamp:
        return ""

    if timestamp.tzinfo is None:
        timestamp = timestamp.replace(tzinfo=PH_TZ)

    timestamp = timestamp.astimezone(PH_TZ)
    
    now = datetime.now(PH_TZ)
    diff = now - timestamp
    seconds = diff.total_seconds()
    minutes = seconds // 60
    hours = seconds // 3600
    days = seconds // 86400
    months = days // 30
    years = days // 365

    if seconds < 60:
        return "just now"
    elif minutes < 60:
        return "1 min ago" if int(minutes) == 1 else f"{int(minutes)} mins ago"
    elif hours < 24:
        return "1 hr ago" if int(hours) == 1 else f"{int(hours)} hrs ago"
    elif days < 30:
        return "1 day ago" if int(days) == 1 else f"{int(days)} days ago"
    elif months < 12:
        return "1 mo ago" if int(months) == 1 else f"{int(months)} mos ago"
    else:
        return "1 yr ago" if int(years) == 1 else f"{int(years)} yrs ago"