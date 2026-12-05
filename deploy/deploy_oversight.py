"""Create (first run) or update in place (later runs) the oversight agent on Agent Runtime.

Updating in place keeps the reasoningEngines/ID path stable, so the Gemini Enterprise
registration does not have to be redone (registration quota is 1/day on Standard).
Usage: uv run --group deploy python deploy/deploy_oversight.py
"""
import os
import pathlib
import sys

import vertexai
from vertexai import agent_engines

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from asha_tai.oversight.agent import root_agent  # noqa: E402

PROJECT = os.environ["GOOGLE_CLOUD_PROJECT"]
LOCATION = os.environ.get("AGENT_RUNTIME_LOCATION", "asia-south1")
BUCKET = os.environ.get("STAGING_BUCKET", f"gs://{PROJECT}-asha-tai-staging")
SA = os.environ.get("RUNTIME_SA", f"asha-tai-runtime@{PROJECT}.iam.gserviceaccount.com")
ID_FILE = ROOT / "deploy" / "oversight_engine.txt"

os.chdir(ROOT)  # extra_packages paths are relative
client = vertexai.Client(project=PROJECT, location=LOCATION)
config = {
    "display_name": "ASHA tAI Oversight",
    "description": "Medical Officer referral approvals and supervisor reports for ASHA tAI (synthetic data).",
    "staging_bucket": BUCKET,
    "requirements": [
        "google-adk>=2.16.0",
        "google-cloud-aiplatform[agent_engines,adk]>=2.11",
        "google-cloud-firestore>=2.20",
        "google-cloud-bigquery>=3.30",
        "pyyaml>=6.0",
    ],
    "extra_packages": ["asha_tai"],
    "env_vars": {
        "GOOGLE_GENAI_USE_ENTERPRISE": "TRUE",
        "ASHA_PROJECT_ID": PROJECT,
        "BQ_DATASET": "asha_tai",
        "GOOGLE_CLOUD_LOCATION": LOCATION,
    },
    "service_account": SA,
    # Budget: scale to zero, smallest size, no keep-alive probe.
    "min_instances": 0,
    "max_instances": 1,
    "resource_limits": {"cpu": "1", "memory": "2Gi"},
    "container_concurrency": 4,
}
app = agent_engines.AdkApp(agent=root_agent)

if ID_FILE.exists():
    name = ID_FILE.read_text().strip()
    print("Updating", name)
    remote = client.agent_engines.update(name=name, agent=app, config=config)
else:
    print("Creating new Agent Runtime resource")
    remote = client.agent_engines.create(agent=app, config=config)
    ID_FILE.write_text(remote.api_resource.name + "\n")
print("Resource:", remote.api_resource.name)
