"""Shared turbopuffer connection settings. The API key is read from .env and never printed."""

import os

import turbopuffer
from dotenv import load_dotenv

load_dotenv()

REGION = os.getenv("TURBOPUFFER_REGION", "aws-us-east-1")  # N. Virginia, closest to Washington, DC
NAMESPACE = os.getenv("TURBOPUFFER_NAMESPACE", "eli-travel-search-v1")
EMBED_MODEL = "nvidia/nemotron-3-embed-8b"
EMBED_DIMS = 1024


def get_namespace():
    if not os.getenv("TURBOPUFFER_API_KEY"):
        raise RuntimeError(
            "No API key found. Open the .env file in this folder and paste your key after "
            "TURBOPUFFER_API_KEY= (no quotes), then save."
        )
    client = turbopuffer.Turbopuffer(region=REGION)  # reads TURBOPUFFER_API_KEY from the environment
    return client.namespace(NAMESPACE)
