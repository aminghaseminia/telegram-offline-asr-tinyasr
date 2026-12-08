#!/usr/bin/env python3
"""End-to-end tests for the OpenAI-compatible server (stdlib unittest).

Run:
    make test-api
    # or: python3 -m unittest -v tests/test_api.py

Uses the tinyasr backend by default. Set TINYASR_TEST_BACKEND=faster-whisper to test
the GPU/Whisper path in an environment where it is installed.
"""

import json
import os
import socket
import subprocess
import sys
import time
import unittest
import urllib.error
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
WAV = os.path.join(ROOT, "testdata", "en.wav")
CLI = os.path.join(ROOT, "bin", "tinyasr-cli")
MODEL = os.path.join(ROOT, "models", "en-ru-uk.tzf")
VAD = os.path.join(ROOT, "models", "silero_vad.onnx")


def free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


def multipart(fields, file_path):
    boundary = "----tinyasrtest" + str(int(time.time() * 1000))
    out = []
    for name, value in fields.items():
        out.append(("--%s\r\n" % boundary).encode())
        out.append(('Content-Disposition: form-data; name="%s"\r\n\r\n' % name).encode())
        out.append(str(value).encode() + b"\r\n")
    with open(file_path, "rb") as f:
        data = f.read()
    out.append(("--%s\r\n" % boundary).encode())
    out.append(b'Content-Disposition: form-data; name="file"; filename="en.wav"\r\n')
    out.append(b"Content-Type: audio/wav\r\n\r\n")
    out.append(data + b"\r\n")
    out.append(("--%s--\r\n" % boundary).encode())
    return b"".join(out), "multipart/form-data; boundary=" + boundary


class ApiTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not os.path.exists(WAV):
            raise unittest.SkipTest("testdata/en.wav missing; run `make test` once")
        if not os.path.exists(CLI):
            raise unittest.SkipTest("bin/tinyasr-cli missing; run `make build`")
        cls.port = free_port()
        backend = os.environ.get("TINYASR_TEST_BACKEND", "tinyasr")
        cmd = [sys.executable, os.path.join(ROOT, "server", "app.py"),
               "--port", str(cls.port), "--backend", backend]
        if backend == "tinyasr":
            cmd += ["--model", MODEL, "--vad", VAD]
        cls.proc = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)
        deadline = time.time() + 120
        while time.time() < deadline:
            if cls.proc.poll() is not None:
                raise RuntimeError("server exited: " + (cls.proc.stderr.read() or ""))
            try:
                urllib.request.urlopen("http://127.0.0.1:%d/health" % cls.port, timeout=1)
                return
            except Exception:
                time.sleep(0.2)
        raise RuntimeError("server did not become healthy")

    @classmethod
    def tearDownClass(cls):
        cls.proc.terminate()
        try:
            cls.proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            cls.proc.kill()

    def post(self, fields):
        body, ctype = multipart(fields, WAV)
        req = urllib.request.Request(
            "http://127.0.0.1:%d/v1/audio/transcriptions" % self.port,
            data=body, headers={"Content-Type": ctype}, method="POST")
        return urllib.request.urlopen(req, timeout=180)

    def test_health(self):
        with urllib.request.urlopen("http://127.0.0.1:%d/health" % self.port, timeout=5) as r:
            d = json.load(r)
        self.assertEqual(d["status"], "ok")
        self.assertIn(d["engine"], ("tinyasr", "faster-whisper"))
        self.assertIn("device", d)
        self.assertTrue(d["languages"])

    def test_models(self):
        with urllib.request.urlopen("http://127.0.0.1:%d/v1/models" % self.port, timeout=5) as r:
            d = json.load(r)
        self.assertEqual(d["object"], "list")
        self.assertTrue(d["data"][0]["id"])

    def test_json(self):
        with self.post({"language": "en", "response_format": "json"}) as r:
            d = json.load(r)
        self.assertTrue(d["text"].strip())

    def test_text(self):
        with self.post({"response_format": "text"}) as r:
            text = r.read().decode()
        self.assertTrue(text.strip())

    def test_srt(self):
        with self.post({"response_format": "srt"}) as r:
            srt = r.read().decode()
        self.assertIn("-->", srt)

    def test_vtt(self):
        with self.post({"response_format": "vtt"}) as r:
            vtt = r.read().decode()
        self.assertTrue(vtt.startswith("WEBVTT"))

    def test_verbose_json(self):
        with self.post({"response_format": "verbose_json"}) as r:
            d = json.load(r)
        self.assertIn("words", d)
        self.assertTrue(d["words"])

    def test_stream_rejected(self):
        with self.assertRaises(urllib.error.HTTPError) as cm:
            self.post({"stream": "true"})
        self.assertEqual(cm.exception.code, 400)

    def test_bad_language(self):
        with self.assertRaises(urllib.error.HTTPError) as cm:
            self.post({"language": "zz"})
        self.assertEqual(cm.exception.code, 400)


if __name__ == "__main__":
    unittest.main()
