from pathlib import Path
from label_studio_sdk import LabelStudio
from collections import defaultdict
import json
import sys
import requests
import time
import os

LS_URL = "http://localhost:8080"

REFRESH_TOKEN = "label_studio_api_key"

MODEL_VERSION = "pii-detector-v1"

LS_WEBHOOK_TARGET = os.getenv(
    "LS_WEBHOOK_TARGET",
    "https://setiform-glandless-wilson.ngrok-free.dev/ls-webhook"
)

_ACCESS_TOKEN = None
_ACCESS_TOKEN_EXPIRY = 0


def get_ls_access_token():
    global _ACCESS_TOKEN, _ACCESS_TOKEN_EXPIRY

    now = time.time()
    if _ACCESS_TOKEN and now < _ACCESS_TOKEN_EXPIRY - 30:
        return _ACCESS_TOKEN

    resp = requests.post(
        f"{LS_URL}/api/token/refresh",
        json={"refresh": REFRESH_TOKEN},
        timeout=10,
    )
    resp.raise_for_status()

    _ACCESS_TOKEN = resp.json()["access"]
    _ACCESS_TOKEN_EXPIRY = now + 300
    return _ACCESS_TOKEN

def create_label_studio_webhook(project_id: int):
    access_token = get_ls_access_token()

    resp = requests.post(
        f"{LS_URL}/api/webhooks/",
        headers={
            "Authorization": f"Bearer {access_token}",
            "Content-Type": "application/json",
        },
        json={
            "project": project_id,
            "url": LS_WEBHOOK_TARGET,
            "actions": ["ANNOTATION_CREATED", "ANNOTATION_UPDATED"],
        },
        timeout=20,
    )

    resp.raise_for_status()

if len(sys.argv) < 2:
    raise ValueError("Usage: python add_predictions.py <PDF_PATH>")

pdf_path = Path(sys.argv[1])
pdf_name = pdf_path.stem

# ANNOT_JSON = Path(f"{pdf_name}_extracted/label_studio_annotations_images.json")
ANNOT_JSON = Path(f"{pdf_name}_extracted/llm_label_studio_predictions.json")
if not ANNOT_JSON.exists():
    raise FileNotFoundError(f"Annotation JSON not found: {ANNOT_JSON}")

with open(ANNOT_JSON, "r", encoding="utf-8") as f:
    raw_tasks = json.load(f)

image_to_results = defaultdict(list)

for task in raw_tasks:
    image_url = task["data"]["image"]
    results = task["annotations"][0]["result"]
    image_to_results[image_url].extend(results)

labels = sorted({
    label
    for results in image_to_results.values()
    for r in results
    for label in r["value"]["rectanglelabels"]
})

label_tags = "\n    ".join(f'<Label value="{l}"/>' for l in labels)

LABEL_CONFIG = f"""
<View>
  <Image name="image" value="$image"/>
  <RectangleLabels name="label" toName="image">
    {label_tags}
  </RectangleLabels>
</View>
""".strip()

ls = LabelStudio(base_url=LS_URL, api_key=REFRESH_TOKEN)

project = ls.projects.create(
    title=pdf_name[:50],
    description=f"Auto-created for PDF: {pdf_path.name}",
    label_config=LABEL_CONFIG,
)

PROJECT_ID = project.id

create_label_studio_webhook(PROJECT_ID)

for image_url, results in image_to_results.items():
    task = ls.tasks.create(
        project=PROJECT_ID,
        data={"image": image_url},
    )

    ls.predictions.create(
        task=task.id,
        model_version=MODEL_VERSION,
        result=results,
    )

output = {
    "project_id": PROJECT_ID,
    "label_studio_url": f"{LS_URL}/projects/{PROJECT_ID}/data",
    "pdf_path": str(pdf_path),
    "webhook_target": LS_WEBHOOK_TARGET,
}

print(json.dumps(output))
