from fastapi import FastAPI, HTTPException
from pydantic import BaseModel
from pathlib import Path
import subprocess
import sys
import json
import requests

from label_studio_sdk import LabelStudio

app = FastAPI()

BASE_DIR = Path(__file__).parent
PYTHON = sys.executable

LS_URL = "http://localhost:8080"
API_KEY = "<label studio_api_key>"

ls = LabelStudio(base_url=LS_URL, api_key=API_KEY)

HEUGO_RESUME_MAP = {}
RESUMED_PROJECTS = set()


class PrepareRequest(BaseModel):
    pdf_path: str


class PublishRequest(BaseModel):
    pdf_path: str


class FinalizeRequest(BaseModel):
    project_id: int
    pdf_path: str


class RegisterResumeRequest(BaseModel):
    project_id: int
    pdf_path: str
    resume_url: str


@app.post("/prepare")
def prepare(req: PrepareRequest):
    pdf = Path(req.pdf_path)
    if not pdf.exists():
        raise HTTPException(status_code=400, detail=f"PDF not found: {pdf}")

    try:
        result = subprocess.run(
            [PYTHON, "coordinates.py", str(pdf)],
            cwd=BASE_DIR,
            capture_output=True,
            text=True,
            check=True
        )
    except subprocess.CalledProcessError as e:
        raise HTTPException(
            status_code=500,
            detail={"error": "coordinates.py failed", "stdout": e.stdout, "stderr": e.stderr}
        )

    return {"status": "prepared", "pdf_name": pdf.stem, "pdf_path": str(pdf), "stdout": result.stdout}


@app.post("/publish")
def publish(req: PublishRequest):
    pdf = Path(req.pdf_path)
    if not pdf.exists():
        raise HTTPException(status_code=400, detail=f"PDF not found: {pdf}")

    try:
        result = subprocess.run(
            [PYTHON, "add_predictions.py", str(pdf)],
            cwd=BASE_DIR,
            capture_output=True,
            text=True,
            check=True
        )
    except subprocess.CalledProcessError as e:
        raise HTTPException(
            status_code=500,
            detail={"error": "add_predictions.py failed", "stdout": e.stdout, "stderr": e.stderr}
        )

    try:
        payload = json.loads(result.stdout.strip())
    except json.JSONDecodeError:
        raise HTTPException(status_code=500, detail={"error": "Invalid JSON from add_predictions.py", "stdout": result.stdout})

    return {"status": "published", **payload}


@app.post("/register_resume")
def register_resume(req: RegisterResumeRequest):
    HEUGO_RESUME_MAP[req.project_id] = {
        "resume_url": req.resume_url,
        "pdf_path": req.pdf_path
    }
    return {"status": "registered", "project_id": req.project_id}


def all_tasks_completed(project_id: int) -> bool:
    tasks = ls.tasks.list(project=project_id)
    for task in tasks:
        task_data = task.model_dump()
        annotations = [
            ann for ann in task_data.get("annotations", [])
            if not ann.get("was_cancelled")
        ]
        if len(annotations) == 0:
            return False
    return True


def resume_heugo(project_id: int):
    entry = HEUGO_RESUME_MAP.get(project_id)
    if not entry:
        return False, "resume_url_not_registered"

    resume_url = entry["resume_url"]

    resp = requests.post(resume_url, json={"project_id": project_id}, timeout=30)

    if resp.status_code >= 300:
        return False, f"resume_failed_{resp.status_code}_{resp.text}"

    return True, "resumed"


@app.post("/ls-webhook")
def label_studio_webhook(payload: dict):
    project_id = payload.get("project", {}).get("id")
    if not project_id:
        return {"ignored": True, "reason": "no_project_id"}

    if not all_tasks_completed(project_id):
        return {"status": "waiting", "project_id": project_id}

    if project_id in RESUMED_PROJECTS:
        return {"status": "already_resumed", "project_id": project_id}

    ok, msg = resume_heugo(project_id)
    if not ok:
        return {"status": "resume_failed", "project_id": project_id, "reason": msg}

    RESUMED_PROJECTS.add(project_id)
    return {"status": "resumed", "project_id": project_id}


@app.post("/finalize")
def finalize(req: FinalizeRequest):
    pdf = Path(req.pdf_path)
    if not pdf.exists():
        raise HTTPException(status_code=400, detail=f"PDF not found: {pdf}")

    try:
        result = subprocess.run(
            [PYTHON, "export_project.py", str(req.project_id), str(pdf)],
            cwd=BASE_DIR,
            capture_output=True,
            text=True,
            check=True
        )
    except subprocess.CalledProcessError as e:
        raise HTTPException(
            status_code=500,
            detail={"error": "export_project.py failed", "stdout": e.stdout, "stderr": e.stderr}
        )

    return {
        "status": "redacted",
        "output_pdf": f"{pdf.stem}_REDACTED.pdf",
        "stdout": result.stdout
    }
