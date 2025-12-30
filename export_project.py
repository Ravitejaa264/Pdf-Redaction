import json
import sys
from pathlib import Path
from label_studio_sdk import LabelStudio
import fitz

LS_URL = "http://localhost:8080"
API_KEY = "<label studio_api_key>"

if len(sys.argv) < 3:
    raise ValueError("Usage: python export_project.py <PROJECT_ID> <PDF_PATH>")

PROJECT_ID = int(sys.argv[1])
PDF_PATH = Path(sys.argv[2])

if not PDF_PATH.exists():
    raise FileNotFoundError(f"PDF not found: {PDF_PATH}")

pdf_name = PDF_PATH.stem
EXTRACTED_DIR = PDF_PATH.parent / f"{pdf_name}_extracted"
WORDS_JSON = EXTRACTED_DIR / "extracted_words.json"

if not WORDS_JSON.exists():
    raise FileNotFoundError(f"extracted_words.json not found at {WORDS_JSON}")

with open(WORDS_JSON, "r", encoding="utf-8") as f:
    extracted_data = json.load(f)

ls = LabelStudio(base_url=LS_URL, api_key=API_KEY)

def intersects(word, rect):
    return not (
        word["x1"] < rect["x0"] or
        word["x0"] > rect["x1"] or
        word["y1"] < rect["y0"] or
        word["y0"] > rect["y1"]
    )

final_output = {}

print(f"Fetching tasks from Label Studio project {PROJECT_ID}")

for task in ls.tasks.list(project=PROJECT_ID):
    task_data = task.model_dump()

    if not task_data.get("annotations"):
        continue

    image_url = task_data["data"]["image"]
    page_num = int(image_url.split("page_")[1].split(".png")[0])
    page_key = f"page_{page_num}"

    if page_key not in extracted_data:
        continue

    page = extracted_data[page_key]
    page_width = page["page_width"]
    page_height = page["page_height"]
    words = page["words"]

    final_output.setdefault(page_key, [])
    final_results = []

    for ann in task_data.get("annotations", []):
        if ann.get("was_cancelled"):
            continue
        if not ann.get("result"):
            continue
        final_results.extend(ann["result"])

    for r in final_results:
        val = r["value"]

        x0 = (val["x"] / 100) * page_width
        y0 = (val["y"] / 100) * page_height
        x1 = x0 + (val["width"] / 100) * page_width
        y1 = y0 + (val["height"] / 100) * page_height

        matched_words = [
            w for w in words
            if intersects(w, {"x0": x0, "y0": y0, "x1": x1, "y1": y1})
        ]

        if matched_words:
            text = " ".join(w["text"] for w in matched_words)
            source = "text"
        else:
            text = None
            source = "visual"

        final_output[page_key].append({
            "entity": val["rectanglelabels"][0],
            "text": text,
            "x0": round(x0, 2),
            "y0": round(y0, 2),
            "x1": round(x1, 2),
            "y1": round(y1, 2),
            "page": page_num - 1,
            "source": source
        })

json_out = EXTRACTED_DIR / "final_annotations_coordinates.json"
with open(json_out, "w", encoding="utf-8") as f:
    json.dump(final_output, f, indent=2, ensure_ascii=False)

print(" Final JSON saved:")
print(f"   {json_out}")

print("\nRedacting PDF")

doc = fitz.open(PDF_PATH)

for page_key, items in final_output.items():
    page_index = int(page_key.split("_")[1]) - 1
    page = doc[page_index]

    for item in items:
        rect = fitz.Rect(
            item["x0"],
            item["y0"],
            item["x1"],
            item["y1"]
        )
        page.add_redact_annot(rect, fill=(0, 0, 0))

for page in doc:
    page.apply_redactions()

out_pdf = PDF_PATH.with_stem(PDF_PATH.stem + "_REDACTED")
doc.save(out_pdf)
doc.close()

print("\n Redacted PDF saved:")
print(f"   {out_pdf}")
