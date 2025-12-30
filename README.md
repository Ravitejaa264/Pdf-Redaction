# Redaction Flow

A comprehensive PDF redaction system that uses AI-powered detection and Label Studio for human-in-the-loop annotation to identify and redact sensitive information from PDF documents, specifically designed for City Council Development Applications.

## Overview

This system automates the detection and redaction of sensitive information from PDF documents through a multi-stage pipeline:

1. **AI Detection**: Uses Google Gemini AI to automatically detect PII (Personal Identifiable Information) and security-sensitive layouts (internal floor plans)
2. **Human Review**: Integrates with Label Studio for human reviewers to validate and refine AI predictions
3. **Automated Redaction**: Exports validated annotations and applies redactions to generate a redacted PDF

## Architecture

The system consists of several components working together:

- **AI Detection Service** (`coordinates.py`): Converts PDFs to images and uses Gemini AI for initial detection
- **Label Studio Integration** (`add_predictions.py`): Creates Label Studio projects and uploads AI predictions
- **API Server** (`heugo_api.py`): FastAPI server that orchestrates the entire workflow
- **Image Server** (`image_server.py`): Serves PDF page images to Label Studio
- **Export & Redaction** (`export_project.py`): Exports annotations and applies redactions to PDFs

## Components

### `coordinates.py`

Converts PDF pages to images and uses Google Gemini AI to detect sensitive information.

**Features:**
- Converts PDF pages to PNG images at 300 DPI
- Uses Gemini 3 Flash Preview model for detection
- Detects two categories:
  - **PII (Personal Identifiable Information)**: Names, emails, phone numbers, signatures
  - **Security-Sensitive Layouts**: Internal floor plans revealing private room layouts
- Generates Label Studio-compatible prediction JSON

**Usage:**
```bash
python coordinates.py <pdf_path>
```

**Output:**
- Creates `{pdf_name}_extracted/` directory
- Saves page images to `served_images/{pdf_id}/`
- Generates `llm_label_studio_predictions.json`

### `add_predictions.py`

Creates a Label Studio project and uploads AI predictions for human review.

**Features:**
- Creates a new Label Studio project with dynamic label configuration
- Uploads tasks (one per PDF page)
- Creates predictions from AI detection results
- Sets up webhooks for annotation completion notifications

**Usage:**
```bash
python add_predictions.py <pdf_path>
```

**Requirements:**
- Requires `{pdf_name}_extracted/llm_label_studio_predictions.json` from `coordinates.py`
- Label Studio must be running at `http://localhost:8080`

**Output:**
- JSON with `project_id`, `label_studio_url`, `pdf_path`, and `webhook_target`

### `heugo_api.py`

FastAPI server that orchestrates the entire redaction workflow.

**Endpoints:**

#### `POST /prepare`
Prepares a PDF for processing by running the AI detection pipeline.

**Request:**
```json
{
  "pdf_path": "path/to/document.pdf"
}
```

**Response:**
```json
{
  "status": "prepared",
  "pdf_name": "document",
  "pdf_path": "path/to/document.pdf",
  "stdout": "..."
}
```

#### `POST /publish`
Publishes AI predictions to Label Studio for human review.

**Request:**
```json
{
  "pdf_path": "path/to/document.pdf"
}
```

**Response:**
```json
{
  "status": "published",
  "project_id": 123,
  "label_studio_url": "http://localhost:8080/projects/123/data",
  "pdf_path": "path/to/document.pdf",
  "webhook_target": "https://..."
}
```

#### `POST /register_resume`
Registers a resume URL that will be called when all annotations are complete.

**Request:**
```json
{
  "project_id": 123,
  "pdf_path": "path/to/document.pdf",
  "resume_url": "https://your-service.com/resume"
}
```

**Response:**
```json
{
  "status": "registered",
  "project_id": 123
}
```

#### `POST /ls-webhook`
Webhook endpoint for Label Studio to notify when annotations are created/updated.

**Behavior:**
- Checks if all tasks in the project have annotations
- If complete, calls the registered resume URL
- Prevents duplicate resume calls

#### `POST /finalize`
Exports annotations from Label Studio and generates the redacted PDF.

**Request:**
```json
{
  "project_id": 123,
  "pdf_path": "path/to/document.pdf"
}
```

**Response:**
```json
{
  "status": "redacted",
  "output_pdf": "document_REDACTED.pdf",
  "stdout": "..."
}
```

### `image_server.py`

Simple FastAPI server that serves PDF page images to Label Studio.

**Features:**
- Serves images from `served_images/` directory
- CORS enabled for cross-origin requests
- Health check endpoint at `/health`

**Usage:**
```bash
python image_server.py
# or
uvicorn image_server:app --port 8000
```

**Access:**
- Images available at `http://localhost:8000/images/{pdf_id}/page_XXX.png`

### `export_project.py`

Exports validated annotations from Label Studio and applies redactions to the PDF.

**Features:**
- Fetches all annotations from a Label Studio project
- Converts Label Studio coordinates to PDF coordinates
- Matches annotations with extracted text (if available)
- Applies black redaction boxes to identified regions
- Generates `{pdf_name}_REDACTED.pdf`

**Usage:**
```bash
python export_project.py <project_id> <pdf_path>
```

**Requirements:**
- Requires `{pdf_name}_extracted/extracted_words.json` (from word extraction process)
- Requires `{pdf_name}_extracted/llm_label_studio_predictions.json`

**Output:**
- `final_annotations_coordinates.json`: Final annotation coordinates
- `{pdf_name}_REDACTED.pdf`: Redacted PDF document

## Setup

### Prerequisites

- Python 3.8+
- Label Studio running at `http://localhost:8080`
- Google Gemini API key

### Installation

1. Install dependencies:
```bash
pip install fastapi uvicorn label-studio-sdk google-genai pymupdf pillow pydantic requests
```

2. Configure environment variables:
```bash
# Set your Gemini API key in coordinates.py
LLM_API_KEY = "your-api-key-here"

# Set Label Studio URL and tokens in relevant files
LS_URL = "http://localhost:8080"
REFRESH_TOKEN = "your-refresh-token"
```

3. Set webhook target (optional):
```bash
export LS_WEBHOOK_TARGET="https://your-ngrok-url.ngrok-free.dev/ls-webhook"
```

### Running the Services

1. **Start Label Studio:**
```bash
label-studio start
```

2. **Start Image Server:**
```bash
uvicorn image_server:app --port 8000
```

3. **Start API Server:**
```bash
uvicorn heugo_api:app --port 5000
```

## Workflow

### Complete Redaction Pipeline

1. **Prepare PDF** (`POST /prepare`)
   - Converts PDF to images
   - Runs AI detection
   - Generates prediction JSON

2. **Publish to Label Studio** (`POST /publish`)
   - Creates Label Studio project
   - Uploads tasks and predictions
   - Sets up webhooks

3. **Human Review** (in Label Studio UI)
   - Reviewers validate/correct AI predictions
   - Add or remove annotations as needed

4. **Register Resume URL** (`POST /register_resume`)
   - Register callback URL for completion notification

5. **Automatic Finalization** (via webhook)
   - When all tasks are annotated, webhook triggers
   - Calls resume URL to continue workflow

6. **Finalize** (`POST /finalize`)
   - Exports annotations
   - Applies redactions
   - Generates redacted PDF

### Manual Workflow

You can also run the scripts manually:

```bash
# Step 1: Run AI detection
python coordinates.py document.pdf

# Step 2: Create Label Studio project
python add_predictions.py document.pdf

# Step 3: Review in Label Studio UI
# Visit the URL provided in step 2

# Step 4: Export and redact
python export_project.py <project_id> document.pdf
```

## Configuration

### Label Studio

- Default URL: `http://localhost:8080`
- Authentication: Uses refresh token for API access
- Webhook actions: `ANNOTATION_CREATED`, `ANNOTATION_UPDATED`

### AI Detection

- Model: `gemini-3-flash-preview`
- Detection categories:
  - PII text (names, emails, phones, signatures)
  - Internal floor plans (security-sensitive layouts)
- Coordinate system: Normalized to 0-1000, converted to percentage for Label Studio

### Image Serving

- Base directory: `served_images/`
- Image format: PNG at 300 DPI
- URL pattern: `http://localhost:8000/images/{pdf_id}/page_{page_num:03d}.png`

## Output Structure

For a PDF named `document.pdf`, the system creates:

```
document_extracted/
├── llm_label_studio_predictions.json    # AI predictions
├── extracted_words.json                  # Extracted text (from separate process)
└── final_annotations_coordinates.json   # Final validated annotations

served_images/
└── document/
    ├── page_001.png
    ├── page_002.png
    └── ...

document_REDACTED.pdf                    # Final redacted PDF
```

