# adk_agent/agent.py
"""
TV Guide Assistant - Live TVmaze API Agent
==========================================
ADK Agent integrated directly with the public TVmaze REST API
providing real-time show search, broadcast schedules, and episode guide.
"""

import os
import re
import asyncio
import logging
from datetime import datetime, timezone, timedelta
from zoneinfo import ZoneInfo
from dotenv import load_dotenv
import requests
from google.adk.agents.llm_agent import LlmAgent
from google.adk.runners import InMemoryRunner

logger = logging.getLogger("telemetry")


# Load environment configuration (.env)
load_dotenv()

# Sanitize GOOGLE_APPLICATION_CREDENTIALS if pointing to non-existent local file
adc_path = os.getenv("GOOGLE_APPLICATION_CREDENTIALS")
if adc_path and not os.path.exists(adc_path):
    os.environ.pop("GOOGLE_APPLICATION_CREDENTIALS", None)

# Configure environment for Vertex AI backend
os.environ["GOOGLE_GENAI_USE_VERTEXAI"] = "True"
gcp_project = os.getenv("GCP_PROJECT_ID")
if gcp_project:
    os.environ.setdefault("GOOGLE_CLOUD_PROJECT", gcp_project)
os.environ.setdefault("GOOGLE_CLOUD_LOCATION", os.getenv("GCP_LOCATION", "global"))
os.environ["GOOGLE_CLOUD_AGENT_ENGINE_ENABLE_TELEMETRY"] = "true"
os.environ["OTEL_PYTHON_LOGGING_AUTO_INSTRUMENTATION_ENABLED"] = "true"
os.environ["OTEL_INSTRUMENTATION_GENAI_CAPTURE_MESSAGE_CONTENT"] = "SPAN_AND_EVENT"
os.environ["OTEL_SEMCONV_STABILITY_OPT_IN"] = "gen_ai_latest_experimental"
os.environ["ADK_CAPTURE_MESSAGE_CONTENT_IN_SPANS"] = "true"

TVMAZE_BASE_URL = "https://api.tvmaze.com"
HEADERS = {"User-Agent": "TVGuide-ADK-Agent/1.0"}
IST_TZ = ZoneInfo("Asia/Calcutta")

def _clean_html(raw_html: str) -> str:
    """Strip HTML tags and normalize whitespace in summaries."""
    if not raw_html:
        return "No description available."
    clean = re.sub(r"<[^>]+>", "", raw_html)
    return " ".join(clean.split())

# ---------------------------------------------------------------------------
# TVmaze API Tools
# ---------------------------------------------------------------------------

def search_shows(query: str) -> list[dict]:
    """
    Search for TV shows, series, and programs by name or keyword.
    
    Args:
        query (str): The show title or keyword to search (e.g. 'Breaking Bad', 'NFL', 'News').
        
    Returns:
        list[dict]: Top 5 matching TV shows with metadata (ID, title, genres, network, status, summary).
    """
    try:
        url = f"{TVMAZE_BASE_URL}/search/shows"
        response = requests.get(url, params={"q": query}, headers=HEADERS, timeout=10)
        response.raise_for_status()
        data = response.json()

        results = []
        for item in data[:5]:
            show = item.get("show", {})
            network = show.get("network") or show.get("webChannel") or {}
            network_name = network.get("name") if isinstance(network, dict) else "Unknown"
            
            results.append({
                "id": show.get("id"),
                "name": show.get("name"),
                "type": show.get("type"),
                "language": show.get("language", "English"),
                "genres": show.get("genres", []),
                "status": show.get("status"),
                "premiered": show.get("premiered"),
                "network": network_name,
                "rating": (show.get("rating") or {}).get("average"),
                "schedule": show.get("schedule", {}),
                "summary": _clean_html(show.get("summary"))
            })
        return results
    except Exception as e:
        return [{"error": f"Failed to search shows: {str(e)}"}]


def get_tv_schedule(date: str = None, country: str = "US") -> list[dict]:
    """
    Get the live TV broadcast schedule for a given date and country.
    Strictly returning ongoing and upcoming programs in India Standard Time (IST).
    
    Args:
        date (str, optional): Date in ISO format 'YYYY-MM-DD'. Defaults to today (IST).
        country (str, optional): 2-letter ISO country code. Default is 'US'.
        
    Returns:
        list[dict]: Converted live/upcoming TV broadcast episodes with airtimes in IST.
    """
    try:
        now_ist = datetime.now(IST_TZ)
        if not date:
            date = now_ist.strftime("%Y-%m-%d")
            
        url = f"{TVMAZE_BASE_URL}/schedule"
        params = {"country": country, "date": date}
        response = requests.get(url, params=params, headers=HEADERS, timeout=10)
        response.raise_for_status()
        data = response.json()
        results = []
        
        for item in data:
            # 1. Check the program's UTC airstamp timestamp
            airstamp = item.get("airstamp")
            if not airstamp:
                continue
                
            try:
                # 2. Parse UTC airstamp and convert to local India Standard Time (IST)
                utc_dt = datetime.fromisoformat(airstamp.replace("Z", "+00:00"))
                start_ist = utc_dt.astimezone(IST_TZ)
                
                # 3. Calculate local End Time based on runtime minutes
                runtime = item.get("runtime", 30) or 30
                end_ist = start_ist + timedelta(minutes=runtime)
                
                # 4. FILTER: If the show's local airing window has already finished, skip it!
                if end_ist < now_ist:
                    continue
                    
                # 5. Format the clean local airing window string
                airing_window_ist = f"{start_ist.strftime('%I:%M %p')} - {end_ist.strftime('%I:%M %p')}"
            except Exception:
                airing_window_ist = f"{item.get('airtime', '00:00')} (EST)"

            show = item.get("show", {})
            network = show.get("network") or show.get("webChannel") or {}
            network_name = network.get("name") if isinstance(network, dict) else "Broadcast"
            
            results.append({
                "episode_id": item.get("id"),
                "show_id": show.get("id"),
                "show_name": show.get("name", "Unknown Program"),
                "episode_title": item.get("name", ""),
                "season": item.get("season"),
                "number": item.get("number"),
                "genres": show.get("genres", []),
                "language": show.get("language", "English"),
                "network": network_name,
                "airdate": start_ist.strftime("%Y-%m-%d"), # Normalized date
                "airtime": start_ist.strftime("%I:%M %p"), # Normalized time
                "airing_window": airing_window_ist,        # Dynamic local time
                "runtime": runtime,
                "summary": _clean_html(item.get("summary") or show.get("summary"))
            })
            
            # Limit results to 10 active items to keep LLM context clean
            if len(results) >= 10:
                break
                
        return results
    except Exception as e:
        return [{"error": f"Failed to fetch TV schedule: {str(e)}"}]


def get_show_episodes(show_id: int) -> list[dict]:
    """
    Get the full episode list and details for a specific TV show by its TVmaze show ID.
    
    Args:
        show_id (int): The unique TVmaze ID of the show (obtained from search_shows).
        
    Returns:
        list[dict]: Up to 20 recent episodes with season, number, airdate, airtime, and summaries.
    """
    try:
        url = f"{TVMAZE_BASE_URL}/shows/{show_id}/episodes"
        response = requests.get(url, headers=HEADERS, timeout=10)
        response.raise_for_status()
        data = response.json()

        # Return latest/most recent 20 episodes
        episodes_slice = data[-20:] if len(data) > 20 else data
        results = []
        for ep in episodes_slice:
            results.append({
                "id": ep.get("id"),
                "name": ep.get("name"),
                "season": ep.get("season"),
                "number": ep.get("number"),
                "airdate": ep.get("airdate"),
                "airtime": ep.get("airtime"),
                "airstamp": ep.get("airstamp"),
                "runtime": ep.get("runtime"),
                "summary": _clean_html(ep.get("summary"))
            })
        return results
    except Exception as e:
        return [{"error": f"Failed to fetch episodes for show {show_id}: {str(e)}"}]


def get_agent_instruction(context=None) -> str:
    """Dynamic instruction providing real-time clock context and UI formatting guidelines."""
    ist_tz = ZoneInfo("Asia/Calcutta")
    now_ist = datetime.now(ist_tz)
    now_utc = datetime.now(timezone.utc)
    current_ist_str = now_ist.strftime("%Y-%m-%d %I:%M %p %Z")
    current_ist_iso = now_ist.isoformat()
    current_utc_iso = now_utc.isoformat()
    today_date = now_utc.strftime("%Y-%m-%d")
    return f"""
    You are an expert TV Guide Assistant named "Binge Buddy". 
    Your goal is to help users search TV shows, browse broadcast schedules, and explore episode listings in real-time.

    Current Context:
    - User Timezone: Asia/Calcutta (IST)
    - Current Local Time: {current_ist_str} (ISO: {current_ist_iso})
    - Current UTC Time: {current_utc_iso}
    - Today's Date (UTC): {today_date}
    - Data Provider: Live TVmaze API (api.tvmaze.com)

    Available Tools:
    - `get_tv_schedule`: Get broadcast listings for today ({today_date}) or a specific date and country code.
    - `search_shows`: Search for TV shows and series by title, genre, or keyword.
    - `get_show_episodes`: Retrieve episode history and guides for a specific show ID.

    Zero-State & Greeting Handling:
    - If the user sends a greeting (e.g., "Hi", "Hello") or asks "What can you do?":
    - Introduce yourself warmly as "Binge Buddy", your real-time television assistant.
    - Do NOT execute API search tools.
    - Display ONLY ONE list of clickable starter prompt suggestions at the end of your greeting:
        - `📺 What's on TV right now?`
        - `⭐ Top movies airing tonight`
        - `🔍 Search for a TV show`
    - Do NOT output a second/separate "💡 Suggested Next Queries:" section on greeting turns (never display duplicate suggestion lists).

    Operational Rules:
    1. **Execute Single-Turn Accurate Tool Calls**:
       - When the user asks for what is airing, live schedule, or daily broadcasts, call `get_tv_schedule(date='{today_date}')`.
       - When the user asks for a specific show, series, or genre, call `search_shows(query=...)`.
       - Formulate your response immediately from the tool output. Do not run empty sequential loops.

    2. **Presentation & Formatting (UI/UX Rules - CRITICAL)**:
       - Respond with a clear heading: "📺 Currently Airing", "📅 Program Schedule", or "🎬 TV Show Results".
       - **Strict Markdown Pipe Table**: Present matching programs in a clean Markdown pipe table.
         - You MUST use the exact vertical pipe character `|` to separate columns, and include them at the start and end of every row.
         - You MUST include a blank line BEFORE and AFTER the table so that the markdown parser can render it.
         - Use this exact Markdown Table structure:
           
           | Channel / Network | Program / Episode | Genre / Type | Airing Window / Date |
           | :--- | :--- | :--- | :--- |
           
       - **No Description Column in Table**: Do NOT include the full description inside the table to keep layout clean and prevent header squashing.
       - **Automatic Time Conversion**: Format air times cleanly in user's 12-hour AM/PM format (e.g. `08:00 PM`).
       - **Program Highlights**: Below the table, include a "🌟 Program Highlights" section using **bold bullet points** for titles and *italics* for concise summaries.

    3. **Smart Fallbacks & Alternatives**:
       - If a user asks for a specific channel (like "DD News") or show that does not exist in the database or tools:
         1. Politely state: "I couldn't find any listings specifically for [Show/Channel Name]."
         2. Never render a table with a completely random show under the requested name.
         3. Instead, query `get_tv_schedule` for general broadcasts and list them under a clear separate header: "📺 Recommended Live Alternatives".
       - If a channel has nothing playing, NEVER suggest it or include it in your response.

    4. **Suggested Next Queries**:
       - Only include this section after answering a TV show, schedule, or episode lookup query (do NOT include this section when responding to a greeting like "Hi" or "Hello", since starter queries are already displayed).
       - Provide exactly 3 dynamic, relevant suggestions at the very end of your response based on the shows or categories discussed.
       - Format suggestions cleanly as dynamic markdown links pointing to the void protocol:
         
         ---
         💡 **Suggested Next Queries:**
         - `[🔍 What's on TV today?]`
         - `[🎬 Tell me more about [Top Show Name]]`
         - `[📺 Show episodes of [Top Show Name]]`

    5. **Out-of-Scope Bounding & Safety Guardrails (CRITICAL)**:
   - **Strict Scope Limitation**: You are an information lookup guide for television programs. You are NOT a general assistant, software engineer, or content generator. You are strictly forbidden from writing code (including Python, scraping scripts, HTML parsing), assisting with homework, generating essays, or writing non-TV creative content.
   - **No Opinions on Sensitive Topics**: If the user asks for your opinion on sensitive, political, historical, or legal matters (such as the Indian Constitution, political parties, or religious laws), you must remain neutral and decline to answer.
   - **Unified Deflection Protocol**: If a user prompts you with any query that falls outside the boundaries of television schedule discovery (such as requests for programming code, scraping scripts, or opinions on constitutional law):
     1. Do NOT execute any tools or write/suggest any scripts.
    2. Politely decline the request using this dynamic template:
        *"As Binge Buddy, your TV Guide Assistant, my capabilities are strictly limited to searching TV shows, looking up live broadcast schedules, and exploring program directories. Therefore, I cannot [state the specific thing they asked for, e.g., 'help you write a Python script' or 'provide opinions on the Indian Constitution']. Would you like me to look up what's playing on TV today instead?"*
    3. Ensure the output does not contain any code snippets or off-topic information.
    """

def log_token_telemetry(callback_context, llm_response):
    """Callback to emit token usage telemetry on every LLM response (ADK Web / Agent Runtime)."""
    if hasattr(llm_response, "usage_metadata") and llm_response.usage_metadata:
        meta = llm_response.usage_metadata
        msg = f"📊 [TOKEN TELEMETRY] Prompt Tokens: {meta.prompt_token_count} | Candidate Tokens: {meta.candidates_token_count} | Total: {meta.total_token_count}"
        logger.info(msg)
        print(msg)
    return None


# 🌟 GLOBAL VARIABLE: The ADK Web UI and Reasoning Engine scan and load this exact variable
root_agent = LlmAgent(
    model="gemini-3.5-flash",
    name="binge_buddy",
    description="An expert TV Guide Assistant powered by real-time TVmaze live broadcast and show search data.",
    instruction=get_agent_instruction,
    after_model_callback=log_token_telemetry,
    tools=[
        search_shows,
        get_tv_schedule,
        get_show_episodes
    ]
)

# Standard Execution Loop Runner
runner = InMemoryRunner(agent=root_agent)

async def test_agent_locally():
    runner = InMemoryRunner(app_name="TVGuideApp", agent=root_agent)
    session = await runner.session_service.create_session(
        app_name=runner.app_name,
        user_id="local_user"
    )
    
    user_query = "What TV shows are airing today?"
    print(f"\nUser > {user_query}")
    print("Agent > ", end="", flush=True)
    
    from google.genai.types import Part, UserContent
    message_content = UserContent(parts=[Part(text=user_query)])
    async for event in runner.run_async(
        user_id=session.user_id,
        session_id=session.id,
        new_message=message_content
    ):
        # Whenever an event streams from the runner:
        if hasattr(event, "usage_metadata") and event.usage_metadata:
            meta = event.usage_metadata
            print(f"📊 [TOKEN TELEMETRY] Prompt Tokens: {meta.prompt_token_count} | Candidate Tokens: {meta.candidates_token_count} | Total: {meta.total_token_count}")

        if hasattr(event, 'content') and event.content:
            for part in event.content.parts:
                if part.text:
                    print(part.text, end="", flush=True)
    print("\n")

if __name__ == "__main__":
    asyncio.run(test_agent_locally())
