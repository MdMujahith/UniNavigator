import os
import uuid
import json
import sys
import asyncio
from flask import Flask, render_template, request, Response, stream_with_context
from dotenv import load_dotenv

# --- 1. ROBUST PATH SETUP ---
current_dir = os.path.dirname(os.path.abspath(__file__))
sys.path.append(os.path.join(current_dir, ".."))
sys.path.append(os.path.join(current_dir, "..", ".."))

# ADK Imports
import google.generativeai as genai
from google.genai import types
from google.adk.runners import InMemoryRunner

# --- 2. IMPORT AGENT ---
try:
    from uninav_agent.agent import uni_navigator_agent

    print("✅ SUCCESS: 'uninav_agent' imported successfully.")
except ImportError:
    uni_navigator_agent = None
    print("❌ ERROR: 'uninav_agent' not found.")

# Load Env
load_dotenv()
API_KEY = os.getenv("GEMINI_API_KEY")
if API_KEY:
    genai.configure(api_key=API_KEY)

app = Flask(__name__)

# Global storage for runners
RUNNERS = {}


def get_runner(session_id):
    """Retrieves or creates an InMemoryRunner."""
    if not API_KEY or not uni_navigator_agent:
        return None
    if session_id not in RUNNERS:
        # Init runner (Synchronous part)
        runner = InMemoryRunner(agent=uni_navigator_agent, app_name="agents")
        RUNNERS[session_id] = runner
    return RUNNERS[session_id]


# --- HELPER: BRIDGE ASYNC TO SYNC ---
def stream_async_generator(async_gen, loop):
    """
    Iterates an async generator synchronously using an event loop.
    This fixes the WSGI streaming issue.
    """
    iter_ = async_gen.__aiter__()
    while True:
        try:
            # Run the loop until the next chunk is ready
            chunk = loop.run_until_complete(iter_.__anext__())
            yield chunk
        except StopAsyncIteration:
            break
        except Exception as e:
            yield json.dumps(
                {"type": "error", "content": f"Stream Error: {str(e)}"}
            ) + "\n"
            break


@app.route("/")
def home():
    session_id = request.args.get("session_id", str(uuid.uuid4()))
    user_id = "user_web"
    return render_template("index.html", session_id=session_id, user_id=user_id)


@app.route("/chat", methods=["POST"])
def chat():
    """
    SYNCHRONOUS Route that manually manages the Async Loop.
    This ensures compatibility with Flask's streaming response.
    """
    data = request.json
    user_input = data.get("message")
    session_id = data.get("session_id")
    user_id = data.get("user_id")

    runner = get_runner(session_id)

    if not runner:
        return {"error": "Agent failed to load. Check logs."}, 500

    # 1. Create a dedicated loop for this request
    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)

    # 2. Ensure Session Exists (Run Async Task Synchronously)
    try:
        loop.run_until_complete(
            runner.session_service.create_session(
                app_name="agents", user_id=user_id, session_id=session_id
            )
        )
    except Exception:
        pass

    # 3. Define the Async Logic
    async def generate_async_logic():
        message = types.Content(
            role="user", parts=[types.Part.from_text(text=user_input)]
        )

        async for event in runner.run_async(
            session_id=session_id, user_id=user_id, new_message=message
        ):
            # Tool Handling
            candidates = getattr(event, "candidates", []) or []
            for candidate in candidates:
                for part in getattr(candidate.content, "parts", []):
                    if hasattr(part, "function_call") and part.function_call:
                        fn = part.function_call
                        yield json.dumps(
                            {"type": "tool_start", "name": fn.name, "args": fn.args}
                        ) + "\n"

                        try:
                            result = await runner.tool_service.call(
                                session_id=session_id,
                                user_id=user_id,
                                name=fn.name,
                                arguments=fn.args,
                            )
                            yield json.dumps(
                                {
                                    "type": "tool_end",
                                    "name": fn.name,
                                    "result": str(result),
                                }
                            ) + "\n"

                            async for f_event in runner.run_tool_response(
                                session_id=session_id,
                                user_id=user_id,
                                tool_response=result,
                            ):
                                if hasattr(f_event, "text") and f_event.text:
                                    yield json.dumps(
                                        {"type": "text", "content": f_event.text}
                                    ) + "\n"
                        except Exception as e:
                            yield json.dumps(
                                {"type": "error", "content": f"Tool Error: {str(e)}"}
                            ) + "\n"

            # Text Handling
            text_content = ""
            if hasattr(event, "text") and event.text:
                text_content += event.text
            if hasattr(event, "content") and event.content:
                for part in event.content.parts:
                    if hasattr(part, "text") and part.text:
                        text_content += part.text

            if text_content:
                yield json.dumps({"type": "text", "content": text_content}) + "\n"

    # 4. Stream the Async Generator via the Sync Wrapper
    return Response(
        stream_with_context(stream_async_generator(generate_async_logic(), loop)),
        mimetype="application/x-ndjson",
    )


if __name__ == "__main__":
    app.run(debug=True, port=5000)
