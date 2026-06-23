import json
import sys
import os
from urllib.parse import urlparse
from scraper import save_html, upload_to_gemini, extract_data, _split_into_chunks,_strip_scripts


def get_bank_folder(url: str) -> str:
    parsed = urlparse(url)
    domain = parsed.netloc
    path = parsed.path.strip("/").replace("/", "_")
    name = f"{domain}_{path}" if path else domain
    folder = os.path.join("outputs", name)
    os.makedirs(folder, exist_ok=True)
    return folder


def scrape(start_url: str):
    folder = get_bank_folder(start_url)
    html_path = os.path.join(folder, "page.html")
    json_path = os.path.join(folder, "output.json")
    print(f"  Saving to: {folder}/")

    print(f"[Page 1] Fetching: {start_url}")
    from scraper import save_html, upload_to_gemini, extract_data, _split_into_chunks, _strip_scripts

    save_html(start_url, filepath=html_path)
    stripped_path = _strip_scripts(html_path)      
    chunk_paths = _split_into_chunks(stripped_path) 

    all_results = []
    for i, chunk_path in enumerate(chunk_paths):
        if len(chunk_paths) > 1:
            print(f"  Processing chunk {i + 1}/{len(chunk_paths)}...")
        print(f"  Uploading to Gemini...")
        gemini_file = upload_to_gemini(chunk_path)
        records = extract_data(gemini_file)
        print(f"  → Extracted {len(records)} records")
        all_results.extend(records)

    with open(json_path, "w", encoding="utf-8") as f:
        json.dump(all_results, f, indent=2, ensure_ascii=False)

    print(f"\nDone. {len(all_results)} records saved to {json_path}")


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print("Usage: python main.py <start_url>")
        sys.exit(1)
    scrape(sys.argv[1])