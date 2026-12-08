#!/usr/bin/env python3
"""Unit tests for the faster-whisper response formatting (no GPU/package needed)."""

import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "server"))
import app  # noqa: E402


class FakeWord:
    def __init__(self, word, start, end):
        self.word, self.start, self.end = word, start, end


class FakeSegment:
    def __init__(self, text, start, end, words):
        self.text, self.start, self.end, self.words = text, start, end, words


class FakeInfo:
    def __init__(self, language, duration):
        self.language, self.duration = language, duration


class FakeModel:
    def transcribe(self, path, **kwargs):
        segs = [
            FakeSegment(" Hello world", 0.0, 1.5, [FakeWord(" Hello", 0.0, 0.6), FakeWord(" world", 0.6, 1.5)]),
            FakeSegment(" Again.", 1.6, 2.4, [FakeWord(" Again.", 1.6, 2.4)]),
        ]
        return iter(segs), FakeInfo("en", 2.4)


class WhisperFormatTest(unittest.TestCase):
    def setUp(self):
        self.old = (app.STATE["backend"], app.STATE["whisper"], app.STATE["beam"])
        app.STATE["backend"] = "faster-whisper"
        app.STATE["whisper"] = FakeModel()
        app.STATE["beam"] = 4

    def tearDown(self):
        app.STATE["backend"], app.STATE["whisper"], app.STATE["beam"] = self.old

    def test_verbose_json(self):
        d = app.transcribe_faster_whisper("x.wav", "en", "verbose_json")
        self.assertEqual(d["language"], "en")
        self.assertEqual(d["text"], "Hello world Again.")
        self.assertEqual(len(d["words"]), 3)
        self.assertEqual(d["words"][0]["text"], "Hello")
        self.assertFalse(d["words"][0]["join"])
        self.assertEqual(d["words"][1]["text"], "world")
        self.assertFalse(d["words"][1]["join"])  # leading space in Whisper's token
        self.assertEqual(len(d["segments"]), 2)

    def test_json(self):
        self.assertEqual(app.transcribe_faster_whisper("x", None, "json"), {"text": "Hello world Again."})

    def test_text(self):
        self.assertEqual(app.transcribe_faster_whisper("x", None, "text"), "Hello world Again.")

    def test_srt(self):
        srt = app.transcribe_faster_whisper("x", None, "srt")
        self.assertIn("00:00:00,000 --> 00:00:01,500", srt)
        self.assertIn("Hello world", srt)

    def test_vtt(self):
        vtt = app.transcribe_faster_whisper("x", None, "vtt")
        self.assertTrue(vtt.startswith("WEBVTT"))
        self.assertIn("00:00:00.000 --> 00:00:01.500", vtt)

    def test_language_passthrough_in_info(self):
        # the fake ignores language; this guards the dispatch signature
        d = app.transcribe_faster_whisper("x", "de", "verbose_json")
        self.assertEqual(d["language"], "en")


if __name__ == "__main__":
    unittest.main()
