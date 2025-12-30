import os
import sys
import json
import uuid
from pathlib import Path
from typing import List

import fitz  # PyMuPDF
from PIL import Image
from pydantic import BaseModel
from google import genai
from google.genai import types


SERVED_ROOT = "served_images"
IMAGE_BASE_URL = "http://localhost:8000/images"
GEMINI_MODEL = "gemini-3-flash-preview"
LLM_API_KEY = "llm_api_key"

os.makedirs(SERVED_ROOT, exist_ok=True)

client = genai.Client(api_key=LLM_API_KEY)

class Detection(BaseModel):
    box_2d: List[int]
    label: str


class DetectionResponse(BaseModel):
    detections: List[Detection]


system_instruction = """You are a Privacy and Security Compliance Assistant for City Council Development Applications.
Your goal is to output bounding boxes for two categories of sensitive data:
1. Personal Identity Information (PII): Specific to the Primary Applicant.
2. Security-Sensitive Layouts: Internal floor plans revealing private rooms.
"""

prompt = """Analyze the image and detect the following two categories of items.
Return bounding boxes in [ymin, xmin, ymax, xmax] normalized to 0-1000.

Category 1: Applicant PII (Text)
Detect names, emails, phone numbers, signatures of private individuals.

Category 2: Internal Floor Plans (Diagrams)
Detect the entire region of any internal floor plan diagram.

Output format: JSON list with keys "label" and "box_2d".
"""

# system_instruction = """You are a Privacy and Security Compliance Assistant for City Council Development Applications. 
# Your goal is to output bounding boxes for two categories of sensitive data:
# 1. **Personal Identity Information (PII)**: Specific to the Primary Applicant.
# 2. **Security-Sensitive Layouts**: Specifically internal floor plans that reveal the layout of private rooms.

# **Visual Definitions for Security-Sensitive Layouts (REDACT THESE):**
# *   **Internal Floor Plans:** Top-down orthogonal views showing interior walls, room connections, door swings, staircases, and furniture layouts.
# *   **Keywords to look for:** "Ground Floor," "First Floor," "Level [X]," "Proposed Floor Plan."
# *   **Scope:** The bounding box must encompass the entire diagram, including the internal walls, room labels, and immediate dimensions.

# **Visual Definitions for Non-Sensitive Layouts (DO NOT REDACT):**
# *   **Elevations:** Side/Front/Rear views showing the exterior facade, roof pitch, windows, and cladding.
# *   **Sections:** Vertical slices through the building (unless they reveal highly detailed security layouts, usually these are treated as structural/technical and allowed).
# *   **Site Plans:** Top-down views of the whole property showing the roof outline, landscaping, and boundary setbacks (no internal room details)."""

# prompt = """Analyze the image and detect the following two categories of items. Return bounding boxes in [ymin, xmin, ymax, xmax] format normalized to 0-1000.

# **Category 1: Applicant PII (Text)**
# Detect names, emails, phone numbers, and signatures of the *private individual* applicants. 
# *   Do NOT detect corporate entities (Architects, Builders, Surveyors).
# *   Do NOT detect Council staff names.

# **Category 2: Internal Floor Plans (Diagrams)**
# Detect the entire region of any diagram depicting an **Internal Floor Plan**.
# *   Look for visual features: interior partition walls, door arcs, room labels (Bed, Bath, Kitchen).
# *   **CRITICAL NEGATIVE CONSTRAINT**: Do NOT select "Elevations" (exterior views), "Sections" (vertical cuts), or "Site Plans" (roof views). If the diagram shows the outside of the house, ignore it.

# Output format: JSON list with keys "label" (either "pii_text" or "sensitive_plan") and "box_2d"."""


config = types.GenerateContentConfig(
    response_mime_type="application/json",
    response_json_schema=DetectionResponse.model_json_schema(),
    system_instruction=system_instruction,
    thinking_config=types.ThinkingConfig(thinking_level="low"),
)


def pdf_page_to_image(page: fitz.Page, dpi: int = 300) -> Image.Image:
    mat = fitz.Matrix(dpi / 72, dpi / 72)
    pix = page.get_pixmap(matrix=mat, alpha=False)
    return Image.frombytes("RGB", (pix.width, pix.height), pix.samples)


def save_pdf_pages_as_images(pdf_path: str):
    doc = fitz.open(pdf_path)

    pdf_id = Path(pdf_path).stem.replace(" ", "_")
    image_dir = os.path.join(SERVED_ROOT, pdf_id)
    os.makedirs(image_dir, exist_ok=True)

    pages = []

    for i, page in enumerate(doc):
        img = pdf_page_to_image(page)
        img_path = os.path.join(image_dir, f"page_{i+1:03d}.png")
        img.save(img_path)
        pages.append((i, img, page))

    return pdf_id, pages


def detect_from_image(image: Image.Image) -> DetectionResponse:
    response = client.models.generate_content(
        model=GEMINI_MODEL,
        contents=[image, prompt],
        config=config,
    )

    raw = response.text.strip()

    if raw.startswith("["):
        raw = f'{{"detections": {raw}}}'

    return DetectionResponse.model_validate_json(raw)


def create_label_studio_predictions(pdf_id, page_no, detections):
    tasks = []

    for det in detections:
        ymin, xmin, ymax, xmax = det.box_2d

        x = xmin / 10
        y = ymin / 10
        w = (xmax - xmin) / 10
        h = (ymax - ymin) / 10

        tasks.append({
            "data": {
                "image": f"{IMAGE_BASE_URL}/{pdf_id}/page_{page_no+1:03d}.png"
            },
            "annotations": [{
                "result": [{
                    "type": "rectanglelabels",
                    "from_name": "label",
                    "to_name": "image",
                    "origin": "prediction",
                    "id": str(uuid.uuid4())[:10],
                    "value": {
                        "x": round(x, 2),
                        "y": round(y, 2),
                        "width": round(w, 2),
                        "height": round(h, 2),
                        "rotation": 0,
                        "rectanglelabels": [det.label],
                    },
                }]
            }]
        })

    return tasks


def run_llm_pipeline(pdf_path: str, output_dir: str):
    pdf_id, pages = save_pdf_pages_as_images(pdf_path)

    all_tasks = []

    for page_no, image, _ in pages:
        print(f" Processing page {page_no + 1}")
        detections = detect_from_image(image)

        for d in detections.detections:
            print( d.label, d.box_2d)

        tasks = create_label_studio_predictions(
            pdf_id, page_no, detections.detections
        )
        all_tasks.extend(tasks)

    output_path = os.path.join(output_dir, "llm_label_studio_predictions.json")
    with open(output_path, "w", encoding="utf-8") as f:
        json.dump(all_tasks, f, indent=2)

    return {
        "pdf_id": pdf_id,
        "pages": len(pages),
        "total_boxes": len(all_tasks),
        "output": output_path,
    }


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print("Usage: python coordinates.py <pdf_path>")
        sys.exit(1)

    pdf_path = sys.argv[1]

    if not os.path.exists(pdf_path):
        print(" PDF not found:", pdf_path)
        sys.exit(1)

    base = Path(pdf_path).stem
    output_dir = f"{base}_extracted"
    os.makedirs(output_dir, exist_ok=True)

    result = run_llm_pipeline(pdf_path, output_dir)

    print("\n LLM detection complete")
    print(result)
