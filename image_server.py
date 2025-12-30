from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles
from fastapi.middleware.cors import CORSMiddleware
import os

IMAGE_ROOT = os.path.abspath("served_images")

os.makedirs(IMAGE_ROOT, exist_ok=True)

app = FastAPI(title="Image Server")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

app.mount("/images", StaticFiles(directory=IMAGE_ROOT), name="images")

@app.get("/health")
def health():
    return {"status": "ok"}