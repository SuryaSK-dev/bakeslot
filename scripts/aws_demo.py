"""Run the integrated React app against actual Lambda handlers and Moto DynamoDB."""
import os
import json
import secrets
import sys
from http.server import HTTPServer, SimpleHTTPRequestHandler
from pathlib import Path
from urllib.parse import urlsplit, parse_qsl

import boto3
from moto import mock_aws
import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
from bakeslot import orders_handler, parser_handler, recovery_handler, schedule_handler, workflow_handler

ROUTES = {
    "/orders": orders_handler,
    "/parse-order": parser_handler,
    "/schedule": schedule_handler,
    "/disruptions": recovery_handler,
    "/desk": workflow_handler,
}


class Gateway(SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=ROOT / "frontend/dist-emulator", **kwargs)

    def do_GET(self):
        if self.path == "/api/review":
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(json.dumps(self.server.review).encode())
            return
        if self.path.startswith("/api/"):
            return self.invoke()
        return super().do_GET()

    def do_POST(self):
        self.invoke()

    def invoke(self):
        parsed = urlsplit(self.path)
        path = parsed.path.removeprefix("/api")
        if path == "/winter" and self.command == "POST":
            host = f"127.0.0.1:{self.server.server_port}"
            if self.headers.get("Host") != host or self.headers.get("Origin") != "http://" + host:
                return self.send_error(403)
            try:
                length = int(self.headers.get("Content-Length","0"))
                if not 0 < length <= 24000:
                    return self.send_error(413)
                result = self.server.winter.execute(json.loads(self.rfile.read(length)),
                                                    self.server.ddb, os.environ["TABLE_NAME"])
                self.send_response(200)
            except (ValueError,TypeError,KeyError,AttributeError) as exc:
                self.send_response(409)
                result = {"message": str(exc) if type(exc) is ValueError else "Check your scenario inputs."}
            self.send_header("Content-Type","application/json")
            self.send_header("Cache-Control","no-store")
            self.end_headers()
            self.wfile.write(json.dumps(result).encode())
            return
        handler = ROUTES.get(path)
        if path.startswith("/disruptions/") and path.endswith("/approve"):
            handler = recovery_handler
        if not handler or self.headers.get("Host") != f"127.0.0.1:{self.server.server_port}":
            return self.send_error(404)
        size = int(self.headers.get("Content-Length", "0"))
        if size > 4096:
            return self.send_error(413)
        event = {"rawPath": path, "headers": {"X-Demo-Passcode": os.environ["DEMO_PASSCODE"],
                 "Idempotency-Key": self.headers.get("Idempotency-Key", "")},
                 "queryStringParameters": dict(parse_qsl(parsed.query)),
                 "body": self.rfile.read(size).decode()}
        kwargs = {} if handler is parser_handler else {"client": self.server.ddb}
        result = handler.lambda_handler(event, None, **kwargs)
        self.send_response(result["statusCode"])
        self.send_header("Content-Type", "application/json")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(result["body"].encode())


@mock_aws
def serve():
    os.environ["TABLE_NAME"] = "local-bakeslot"
    os.environ["DEMO_PASSCODE"] = secrets.token_urlsafe()
    client = boto3.client("dynamodb", region_name="ap-south-1")
    template = yaml.load((ROOT / "template.yaml").read_text(encoding="utf8"), Loader=yaml.BaseLoader)
    client.create_table(TableName=os.environ["TABLE_NAME"], **template["Resources"]["BakeSlotTable"]["Properties"])
    from winter import WinterService
    winter = "--winter" in sys.argv
    review = "--review" in sys.argv or winter
    with HTTPServer(("127.0.0.1", 5297 if winter else 5295 if review else 5294), Gateway) as server:
        server.winter = WinterService()
        server.review = {}
        if review:
            from review_data import populate
            server.review = populate(client)
        server.ddb = client
        server.serve_forever()


if __name__ == "__main__":
    serve()
