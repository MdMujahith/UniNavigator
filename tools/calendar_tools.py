import os
import datetime
from tinydb import TinyDB, Query
from google.adk.tools import FunctionTool

# --- 1. SETUP DATABASE ---
BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DB_PATH = os.path.join(BASE_DIR, "sample_calendar.json")

# Initialize TinyDB
db = TinyDB(DB_PATH, indent=4, separators=(",", ": "))
calendar_table = db.table("events")


# --- 2. THE TOOL LOGIC ---
def get_calendar_events(days: int = 7) -> str:
    """
    Fetches calendar events from the local database for a specified duration.

    Args:
        days (int): The number of days to look ahead.
                    The Agent should decide this value based on the user's query
                    (e.g., 1 for 'today', 7 for 'this week', 30 for 'this month').
                    Defaults to 7 if not specified.
    """
    print(f"\n--- 🗓️ TOOL CALLED: get_calendar_events(days={days}) ---")

    # Calculate Date Range
    start_date = datetime.date.today()
    end_date = start_date + datetime.timedelta(days=days)

    # Query Database
    Event = Query()
    results = calendar_table.search(
        (Event.date >= str(start_date)) & (Event.date <= str(end_date))
    )

    if not results:
        return f"No events found for the next {days} days. (Check dates in sample_calendar.json)"

    # Format Output
    formatted_events = []
    for item in results:
        formatted_events.append(f"{item['date']} {item['time']}: {item['event']}")

    output = "\n".join(formatted_events)
    print(f"--- ✅ Found {len(results)} events in {DB_PATH} ---")

    return output


# --- 3. EXPORT TOOL ---
calendar_tool = FunctionTool(get_calendar_events)
