#!/usr/bin/env python3
"""
MinerU PDF Batch Parser
=======================
Batch process PDFs through MinerU API and convert to Markdown + images.

Usage:
    # Set your API token first:
    export MINERU_TOKEN="your_token_here"

    # Parse all PDFs in a directory:
    python batch_parse.py /path/to/pdf/directory

    # Specify output directory:
    python batch_parse.py /path/to/pdf/directory -o /path/to/output

    # Force re-parse (ignore already parsed files):
    python batch_parse.py /path/to/pdf/directory --force
"""

import requests
import time
import zipfile
import io
import os
import sys
import argparse
import threading

API_BASE = "https://mineru.net/api/v4"
POLL_INTERVAL = 15  # seconds between polls
POLL_TIMEOUT = 3600  # 1 hour per batch

print_lock = threading.Lock()


def log(msg):
    with print_lock:
        print(msg, flush=True)


def get_token():
    """Get MinerU API token from environment variable."""
    token = os.environ.get("MINERU_TOKEN")
    if not token:
        print("ERROR: MINERU_TOKEN environment variable not set.")
        print("  export MINERU_TOKEN=\"your_token_here\"")
        print("  or create a .env file (see .env.example)")
        sys.exit(1)
    return token


def get_all_pdfs(pdf_dir):
    """Get all PDF files from source directory."""
    return sorted(f for f in os.listdir(pdf_dir)
                  if f.lower().endswith('.pdf') and os.path.isfile(os.path.join(pdf_dir, f)))


def is_already_parsed(pdf_name, output_dir):
    """Check if a PDF has already been parsed (full.md exists)."""
    pdf_base = os.path.splitext(pdf_name)[0]
    full_md_path = os.path.join(output_dir, pdf_base, "full.md")
    return os.path.exists(full_md_path)


def get_remaining_pdfs(pdf_dir, output_dir, force=False):
    """Get PDFs that haven't been parsed yet."""
    all_pdfs = get_all_pdfs(pdf_dir)
    if force:
        return all_pdfs
    remaining = []
    for pdf in all_pdfs:
        if is_already_parsed(pdf, output_dir):
            log(f"Skipping (already parsed): {pdf}")
        else:
            remaining.append(pdf)
    return remaining


def download_and_extract(zip_url):
    """Download zip and extract full.md content and images."""
    resp = requests.get(zip_url, timeout=120)
    resp.raise_for_status()
    md_content = None
    images = {}
    with zipfile.ZipFile(io.BytesIO(resp.content)) as zf:
        for name in zf.namelist():
            if name.endswith("full.md"):
                md_content = zf.read(name).decode("utf-8")
            elif name.startswith("images/") and not name.endswith("/"):
                images[name] = zf.read(name)
    if md_content is None:
        raise RuntimeError("full.md not found in zip")
    return md_content, images


def save_result(pdf_name, md_content, images, pdf_dir, output_dir):
    """Save parsing result: full.md + images + pdf symlink."""
    pdf_base = os.path.splitext(pdf_name)[0]
    out_dir = os.path.join(output_dir, pdf_base)
    os.makedirs(out_dir, exist_ok=True)

    # Save markdown
    md_path = os.path.join(out_dir, "full.md")
    with open(md_path, "w", encoding="utf-8") as f:
        f.write(md_content)
    log(f"  Markdown saved: {md_path}")

    # Save images
    if images:
        img_dir = os.path.join(out_dir, "images")
        os.makedirs(img_dir, exist_ok=True)
        for img_name, img_data in images.items():
            img_filename = os.path.basename(img_name)
            with open(os.path.join(img_dir, img_filename), "wb") as f:
                f.write(img_data)
        log(f"  Images saved: {len(images)} files")

    # Create symlink to original PDF
    pdf_src = os.path.join(pdf_dir, pdf_name)
    pdf_link = os.path.join(out_dir, pdf_name)
    if not os.path.exists(pdf_link) and not os.path.islink(pdf_link):
        os.symlink(pdf_src, pdf_link)
        log(f"  PDF symlink created")

    return out_dir


def submit_and_upload(pdf_list, pdf_dir, header):
    """Submit a batch and upload all files."""
    url = f"{API_BASE}/file-urls/batch"
    data = {"files": [{"name": f} for f in pdf_list], "model_version": "vlm"}
    resp = requests.post(url, headers=header, json=data)
    result = resp.json()
    if result["code"] != 0:
        raise RuntimeError(f"Batch submit failed: {result}")

    batch_id = result["data"]["batch_id"]
    file_urls = result["data"]["file_urls"]
    log(f"  batch_id: {batch_id}")

    failed = []
    for i, pdf_name in enumerate(pdf_list):
        try:
            pdf_path = os.path.join(pdf_dir, pdf_name)
            with open(pdf_path, "rb") as f:
                put_resp = requests.put(file_urls[i], data=f, timeout=120)
            if put_resp.status_code not in (200, 201):
                failed.append(pdf_name)
                log(f"  Upload failed: {pdf_name[:50]} (HTTP {put_resp.status_code})")
        except Exception as e:
            failed.append(pdf_name)
            log(f"  Upload error: {pdf_name[:50]} ({e})")

    uploaded = [f for f in pdf_list if f not in failed]
    log(f"  Uploaded {len(uploaded)}/{len(pdf_list)} files")
    return batch_id, failed, uploaded


def process_batch(pdf_list, pdf_dir, output_dir, header, batch_idx):
    """Process a batch of PDFs."""
    label = f"B{batch_idx+1}"
    results = []

    if not pdf_list:
        return results

    log(f"\n[{label}] Starting batch with {len(pdf_list)} files")

    try:
        batch_id, upload_failed, uploaded = submit_and_upload(pdf_list, pdf_dir, header)
    except Exception as e:
        log(f"[{label}] Submit failed: {e}")
        for f in pdf_list:
            results.append((f, False, f"SUBMIT_FAILED: {e}"))
        return results

    for f in upload_failed:
        results.append((f, False, "UPLOAD_FAILED"))

    if not uploaded:
        return results

    pending = set(uploaded)
    start = time.time()

    while pending and time.time() - start < POLL_TIMEOUT:
        try:
            resp = requests.get(
                f"{API_BASE}/extract-results/batch/{batch_id}", headers=header
            )
            batch_result = resp.json()
            if batch_result["code"] != 0:
                time.sleep(POLL_INTERVAL)
                continue
            items = batch_result["data"]["extract_result"]
        except Exception:
            time.sleep(POLL_INTERVAL)
            continue

        for item in items:
            fname = item.get("file_name", "")
            state = item.get("state", "")

            if fname not in pending:
                continue

            if state == "done":
                pending.discard(fname)
                try:
                    md_content, images = download_and_extract(item["full_zip_url"])
                    out_dir = save_result(fname, md_content, images, pdf_dir, output_dir)
                    results.append((fname, True, out_dir))
                    log(f"[{label}] OK  {fname[:55]}")
                except Exception as e:
                    results.append((fname, False, f"SAVE_ERROR: {e}"))
                    log(f"[{label}] ERR {fname[:55]} ({e})")

            elif state == "failed":
                pending.discard(fname)
                err = item.get("err_msg", "unknown")
                results.append((fname, False, f"FAILED: {err}"))
                log(f"[{label}] FAIL {fname[:55]} ({err})")

        if pending:
            elapsed = int(time.time() - start)
            done = len(uploaded) - len(pending)
            log(f"[{label}] {done}/{len(uploaded)} done, {len(pending)} pending ({elapsed}s)")
            time.sleep(POLL_INTERVAL)

    for fname in pending:
        results.append((fname, False, "TIMEOUT"))
        log(f"[{label}] TIMEOUT {fname[:55]}")

    ok = sum(1 for _, s, _ in results if s)
    log(f"[{label}] Complete: {ok}/{len(results)} succeeded")
    return results


def main():
    parser = argparse.ArgumentParser(description="MinerU PDF Batch Parser")
    parser.add_argument("pdf_dir", help="Directory containing PDF files to parse")
    parser.add_argument("-o", "--output", help="Output directory (default: <pdf_dir>/parsed_paper)")
    parser.add_argument("--force", action="store_true", help="Force re-parse all files")
    args = parser.parse_args()

    pdf_dir = os.path.abspath(args.pdf_dir)
    output_dir = os.path.abspath(args.output) if args.output else os.path.join(pdf_dir, "parsed_paper")

    if not os.path.isdir(pdf_dir):
        print(f"ERROR: Directory not found: {pdf_dir}")
        sys.exit(1)

    # Load .env file if exists
    env_path = os.path.join(os.path.dirname(__file__), ".env")
    if os.path.exists(env_path):
        with open(env_path) as f:
            for line in f:
                line = line.strip()
                if line and not line.startswith("#") and "=" in line:
                    key, value = line.split("=", 1)
                    os.environ.setdefault(key.strip(), value.strip())

    token = get_token()
    header = {
        "Content-Type": "application/json",
        "Authorization": f"Bearer {token}"
    }

    os.makedirs(output_dir, exist_ok=True)

    all_pdfs = get_all_pdfs(pdf_dir)
    remaining = get_remaining_pdfs(pdf_dir, output_dir, force=args.force)

    log(f"PDF directory:  {pdf_dir}")
    log(f"Output directory: {output_dir}")
    log(f"Total PDFs: {len(all_pdfs)}")
    log(f"Already parsed: {len(all_pdfs) - len(remaining)}")
    log(f"Remaining: {len(remaining)}")

    if not remaining:
        log("All PDFs have been parsed!")
        return

    all_results = []
    for idx, pdf in enumerate(remaining):
        log(f"\n[{idx+1}/{len(remaining)}] Processing: {pdf}")
        try:
            results = process_batch([pdf], pdf_dir, output_dir, header, idx)
            all_results.extend(results)
        except Exception as e:
            log(f"Batch processing error: {e}")

    # Summary
    log("\n" + "=" * 60)
    log("PARSING COMPLETE")
    log("=" * 60)
    success = sum(1 for _, s, _ in all_results if s)
    failed = [(f, i) for f, s, i in all_results if not s]
    log(f"Success: {success}")
    log(f"Failed:  {len(failed)}")
    if failed:
        log("\nFailed files:")
        for f, info in failed:
            log(f"  - {f} ({info})")


if __name__ == "__main__":
    main()
