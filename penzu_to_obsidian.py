"""
penzu_to_obsidian.py
--------------------
Converts the posts.json or posts.jsonl produced by penzu_export.py into individual
Markdown files ready to drop into an Obsidian vault.

Usage:
    python penzu_to_obsidian.py

Expects posts.json or posts.jsonl in the same directory.
Writes .md files to ./obsidian_notes/
"""

import json
import os
import re
from pathlib import Path


INPUT_FILE = "posts.json"
CHECKPOINT_FILE = "posts.jsonl"
OUTPUT_DIR = "obsidian_notes"


def sanitize_filename(name: str) -> str:
    """Remove characters that are invalid in filenames across platforms."""
    cleaned = re.sub(r'[\\/:*?"<>|\r\n\t]', " ", name).strip()
    return re.sub(r"\s+", " ", cleaned)


def load_posts() -> list[dict]:
    """Loads posts from posts.json or posts.jsonl, deduplicating by ID."""
    posts_by_id = {}
    ordered_ids = []

    jsonl_path = Path(CHECKPOINT_FILE)
    if jsonl_path.exists():
        with open(jsonl_path, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    item = json.loads(line)
                    item_id = str(item.get("id"))
                    if item_id not in posts_by_id:
                        ordered_ids.append(item_id)
                    posts_by_id[item_id] = item
                except Exception:
                    pass

    json_path = Path(INPUT_FILE)
    if not posts_by_id and json_path.exists():
        with open(json_path, "r", encoding="utf-8") as f:
            try:
                items = json.load(f)
                for item in items:
                    item_id = str(item.get("id"))
                    if item_id not in posts_by_id:
                        ordered_ids.append(item_id)
                    posts_by_id[item_id] = item
            except Exception:
                pass

    return [posts_by_id[i] for i in ordered_ids]


def convert():
    posts = load_posts()
    if not posts:
        print(f"ERROR: Neither '{INPUT_FILE}' nor '{CHECKPOINT_FILE}' found with valid entries.")
        print("Run penzu_export.py first to export your entries.")
        return

    output_path = Path(OUTPUT_DIR)
    output_path.mkdir(exist_ok=True)

    # Track filenames to avoid collisions (multiple entries on same date with same title)
    used_filenames: dict[str, int] = {}

    for post in posts:
        date_str = (post.get("created_at") or "0000-00-00")[:10]
        title = (post.get("title") or "Untitled").strip()
        safe_title = sanitize_filename(title)
        base_filename = f"{date_str} {safe_title}"

        # Truncate if excessively long for filesystem limits
        if len(base_filename) > 120:
            base_filename = base_filename[:117] + "..."

        # Handle duplicate filenames
        if base_filename in used_filenames:
            used_filenames[base_filename] += 1
            filename = f"{base_filename} ({used_filenames[base_filename]}).md"
        else:
            used_filenames[base_filename] = 0
            filename = f"{base_filename}.md"

        raw_tags = post.get("tags", [])
        tags = [t["name"] if isinstance(t, dict) and "name" in t else str(t) for t in raw_tags]
        plaintext = post.get("plaintext") or ""

        # Build YAML frontmatter
        frontmatter_tags = "\n".join(f"  - {t}" for t in tags) if tags else ""
        frontmatter = f"---\ndate: {date_str}\n"
        if frontmatter_tags:
            frontmatter += f"tags:\n{frontmatter_tags}\n"
        frontmatter += "source: penzu\n---\n"

        # Inline tags for Obsidian tag search
        tag_line = "  ".join(f"#{t}" for t in tags) if tags else ""

        content = frontmatter
        content += f"\n# {title}\n\n"
        if tag_line:
            content += f"{tag_line}\n\n"
        content += plaintext

        file_path = output_path / filename
        with open(file_path, "w", encoding="utf-8") as f:
            f.write(content)

    print(f"Done! {len(posts)} notes written to '{OUTPUT_DIR}/'")
    print("Open that folder as your Obsidian vault, or copy its contents into an existing vault.")


if __name__ == "__main__":
    convert()
