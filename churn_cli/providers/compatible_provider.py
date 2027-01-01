"""A single Chat Completions request to an explicitly selected API root."""

import http.client
import json
import os
from urllib.parse import urlsplit

from .base import BaseProvider
from .. import config as cfgmod


class CompatibleProvider(BaseProvider):
    def get_client(self):
        root = os.getenv("CHURN_COMPATIBLE_BASE_URL", "").strip()
        try:
            url = urlsplit(root)
            host, port = url.hostname, url.port
        except ValueError:
            return None
        if not host or url.username is not None or url.query or url.fragment:
            return None
        if url.scheme == "https":
            connection = http.client.HTTPSConnection
        elif url.scheme == "http" and host in {"localhost", "127.0.0.1", "::1"}:
            connection = http.client.HTTPConnection
        else:
            return None
        return connection(host, port, timeout=120), url.path.rstrip("/") + "/chat/completions"

    def call_model(self, prompt: str) -> str | None:
        model = os.getenv("CHURN_COMPATIBLE_MODEL", "").strip()
        if not model:
            print("Set CHURN_COMPATIBLE_MODEL to the model ID served by your endpoint.")
            return None
        client = self.get_client()
        if client is None:
            print("Set CHURN_COMPATIBLE_BASE_URL to an HTTPS API root or http://localhost:8000/v1.")
            return None

        connection, path = client
        headers = {"Content-Type": "application/json"}
        key = cfgmod.get_api_key("compatible")
        if key:
            headers["Authorization"] = f"Bearer {key}"
        payload = {"model": model, "messages": [{"role": "user", "content": prompt}]}
        try:
            connection.request("POST", path, body=json.dumps(payload), headers=headers)
            response = connection.getresponse()
            if response.status != 200:
                print(f"Compatible endpoint returned HTTP {response.status}. Check the API root, model and key.")
                return None
            data = json.loads(response.read())
            text = data["choices"][0]["message"]["content"]
            if isinstance(text, str) and text.strip():
                return text.strip()
        except (OSError, http.client.HTTPException, UnicodeEncodeError):
            print("Could not complete the endpoint request. Check the server before retrying.")
            return None
        except (ValueError, KeyError, TypeError, IndexError):
            pass
        finally:
            connection.close()
        print("Expected a non-streaming Chat Completions response with message content.")
        return None
