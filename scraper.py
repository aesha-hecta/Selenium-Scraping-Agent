import os
import json
import time
from dotenv import load_dotenv
from google import genai
from selenium import webdriver
from selenium.webdriver.chrome.options import Options
import re
import random

load_dotenv()

api_key = os.environ.get("GEMINI_API_KEY")
if not api_key:
    raise ValueError("GEMINI_API_KEY not set.")

client = genai.Client(api_key=api_key)

CHUNK_SIZE_BYTES = 75_000  # 75KB — fewer records per chunk = less output tokens needed

EXTRACT_PROMPT = """
You are extracting property auction listings from this HTML page or a chunk of a larger page.
Extract ALL listings you find — even if the HTML looks incomplete or starts mid-structure, extract whatever records are present.

For each, return a JSON object with ONLY the fields present:
- borrower_name
- property_address  (keep concise — city/area/state only, skip full legal description)
- auction_date  (date only, e.g. "24-04-2026", skip time and extension details) 
- auction_price
- notice_pdf_link  (full absolute URL — fix relative links using the base URL in the page and return the COMPLETE URL on a single line, no line breaks within the URL)
- property_type

Return ONLY a JSON array. No markdown, no explanation, no code fences.
If nothing found, return: []
"""



def get_driver():
    opts = Options()
    opts.add_argument("--headless")
    opts.add_argument("--no-sandbox")
    opts.add_argument("--disable-dev-shm-usage")
    opts.add_argument("--disable-blink-features=AutomationControlled")
    opts.add_argument("--user-agent=Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/149.0.0.0 Safari/537.36")
    opts.add_experimental_option("excludeSwitches", ["enable-automation"])
    opts.add_experimental_option("useAutomationExtension", False)

    driver = webdriver.Chrome(options=opts)
    driver.execute_script("Object.defineProperty(navigator, 'webdriver', {get: () => undefined})")
    return driver


def save_html(url: str, filepath: str = "page.html", wait: int = 10):
    """Use Selenium to render JS and save the full HTML."""
    driver = get_driver()
    try:
        driver.get(url)
        time.sleep(wait + random.uniform(1, 3))
        with open(filepath, "w", encoding="utf-8") as f:
            f.write(driver.page_source)
    finally:
        driver.quit()


def _split_into_chunks(filepath: str) -> list[str]:
    """
    Split purely by file size. Returns list of file paths to process.
    """
    with open(filepath, "rb") as f:
        data = f.read()

    size_kb = len(data) // 1024
    print(f"  HTML size: {size_kb}KB")

    if len(data) <= CHUNK_SIZE_BYTES:
        return [filepath]

    print(f"  File too large, splitting into ~{CHUNK_SIZE_BYTES // 1024}KB chunks...")
    folder = os.path.dirname(filepath)
    chunk_paths = []
    start = 0
    idx = 0

    while start < len(data):
        end = min(start + CHUNK_SIZE_BYTES, len(data))
        # Walk back to a tag boundary so we never cut mid-tag
        if end < len(data):
            while end > start and data[end:end + 1] != b">":
                end -= 1
            end += 1  # include the closing >

        chunk_path = os.path.join(folder, f"page_chunk{idx}.html")
        with open(chunk_path, "wb") as f:
            f.write(data[start:end])
        print(f"  Chunk {idx}: {len(data[start:end]) // 1024}KB")
        chunk_paths.append(chunk_path)
        start = end
        idx += 1

    return chunk_paths


def _strip_scripts(filepath: str) -> str:
    """Remove <script>...</script> blocks — they confuse Gemini with JS syntax.
    Writes a cleaned file alongside the original and returns its path."""
    with open(filepath, "r", encoding="utf-8", errors="replace") as f:
        html = f.read()
    cleaned = re.sub(r"<script[^>]*>.*?</script>", "", html, flags=re.DOTALL | re.IGNORECASE)
    cleaned_path = os.path.join(os.path.dirname(filepath), os.path.basename(filepath).replace(".html", "_clean.html"))
    with open(cleaned_path, "w", encoding="utf-8") as f:
        f.write(cleaned)
    return cleaned_path


def upload_to_gemini(filepath: str) -> genai.types.File:
    """Strip scripts, then upload HTML file to Gemini Files API."""
    filepath = _strip_scripts(filepath)
    uploaded = client.files.upload(
        file=filepath,
        config={"mime_type": "text/html"},
    )
    while uploaded.state.name == "PROCESSING":
        time.sleep(1)
        uploaded = client.files.get(name=uploaded.name)
    return uploaded


def ask_gemini(file: genai.types.File, prompt: str) -> str:
    response = client.models.generate_content(
        model="gemini-2.5-flash",
        contents=[file, prompt],
        config={"max_output_tokens": 65536,
        "thinking_config": {"thinking_budget": 0}},
    )
    return response.text.strip()


def extract_data(file: genai.types.File) -> list[dict]:
    try:
        raw = ask_gemini(file, EXTRACT_PROMPT)
        if raw.startswith("```"):
            raw = raw.split("```")[1]
            if raw.startswith("json"):
                raw = raw[4:]
        return json.loads(raw.strip())
    except Exception as e:
        print(f"  Gemini extract error: {e}")
        print(f"  Gemini raw output was:\n{raw[:500]}")
        return []