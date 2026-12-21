"""Novas Sprache ohne Ton, Mikrofon und Netz: python -m unittest tests.test_nova_voice"""
from __future__ import annotations

import io
import tempfile
import threading
import time
import unittest
import zipfile
from pathlib import Path

from tests.nova_harness import app, make_ctx

from PySide6.QtCore import QObject, Signal  # noqa: E402

from core.nova.voice import audio, live, ptt, samples, speech, voices, wake  # noqa: E402

LOUD = (b"\x00\x40" * 1600)  # 16-Bit, deutlich über der Schwelle
QUIET = b"\x00\x00" * 1600


def wait_for(condition, seconds: float = 3.0) -> bool:
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        app().processEvents()
        if condition():
            return True
        time.sleep(0.01)
    return condition()


class FakeMic:
    def __init__(self, on_chunk, device=""):
        self.on_chunk = on_chunk
        self.device = device
        self.is_open = False
        self.level = 0.0

    def open(self):
        self.is_open = True

    def close(self):
        self.is_open = False


class FakeWorker(QObject):
    transcribed = Signal(str)
    failed = Signal(str)
    finished = Signal()

    def __init__(self, text: str, wav: bytes):
        super().__init__()
        self.text = text
        self.wav = wav

    def start(self):
        self.transcribed.emit(self.text)
        self.finished.emit()


class Voices(unittest.TestCase):
    def test_all_providers(self):
        found = voices.all_voices(windows=[voices.Voice(voices.WINDOWS, "sapi:HKEY\\Hedda", "Hedda")])
        providers = {voice.provider for voice in found}
        self.assertEqual(providers, {voices.GEMINI, voices.OPENAI, voices.XAI, voices.WINDOWS})
        self.assertEqual(len([v for v in found if v.provider == voices.GEMINI]), len(voices.GEMINI_VOICES))
        self.assertIn("openai:coral", {v.key for v in found})
        self.assertIn("xai:eve", {v.key for v in found})
        self.assertEqual(len({v.key for v in found}), len(found))

    def test_windows_only_on_windows(self):
        import sys
        if sys.platform != "win32":
            self.assertEqual(voices.windows_voices(), [])

    def test_prefix_parsing(self):
        self.assertEqual(voices.parse_voice("openai:coral"), ("openai", "coral"))
        self.assertEqual(voices.parse_voice("xai:eve"), ("xai", "eve"))
        self.assertEqual(voices.parse_voice("Zephyr"), ("gemini", "Zephyr"))  # alter Wert ohne Präfix
        self.assertEqual(voices.parse_voice("Kore", "openai"), ("gemini", "Kore"))
        self.assertEqual(voices.parse_voice("coral", "openai"), ("openai", "coral"))
        self.assertEqual(voices.parse_voice("", "openai"), ("openai", "marin"))
        self.assertEqual(voices.parse_voice("windows:sapi:HKEY\\X"), ("windows", "sapi:HKEY\\X"))
        self.assertEqual(voices.parse_voice("unsinn"), ("gemini", "Zephyr"))
        self.assertEqual(voices.chosen({"voice": "shimmer", "voice_provider": "openai"}), ("openai", "shimmer"))
        self.assertEqual(voices.find("openai:nova").trait, voices.OPENAI_VOICES["nova"])

    def test_speaking_voice_falls_back(self):
        ctx = make_ctx()
        ctx.config.set("nova.voice", "openai:coral")
        self.assertEqual(voices.speaking_voice(ctx.nova), ("gemini", "Zephyr"))  # kein OpenAI-Key
        ctx.config.keys["openai_api_key"] = "sk-test"
        self.assertEqual(voices.speaking_voice(ctx.nova), ("openai", "coral"))


class Sentences(unittest.TestCase):
    def test_cuts_sentences(self):
        cutter = speech.SentenceCutter()
        self.assertEqual(cutter.feed("Hallo, das ist **wichtig**. Und"), ["Hallo, das ist wichtig."])
        self.assertEqual(cutter.feed(" noch ein Satz, der weitergeht! Rest"), ["Und noch ein Satz, der weitergeht!"])
        self.assertEqual(cutter.flush(), ["Rest"])

    def test_skips_code_and_links(self):
        cutter = speech.SentenceCutter()
        spoken = cutter.feed("Schau hier: ```print('geheim')``` und [die Seite](https://x.y) lesen. ")
        spoken += cutter.flush()
        text = " ".join(spoken)
        self.assertNotIn("geheim", text)
        self.assertIn("die Seite", text)
        self.assertNotIn("https", text)

    def test_long_sentence_cut_at_pause(self):
        cutter = speech.SentenceCutter()
        parts = cutter.feed("Ein sehr langer Satz ohne Punkt, " * 6)
        self.assertTrue(parts)
        self.assertTrue(all(len(part) < 200 for part in parts))

    def test_style(self):
        self.assertEqual(speech.styled("Hallo.", ""), "Hallo.")
        self.assertTrue(speech.styled("Hallo.", "ruhig").startswith("Sprich ruhig: "))

    def test_speech_per_provider(self):
        self.assertIsInstance(speech.make_speech("openai", "k", "coral"), speech.OpenAISpeech)
        self.assertIsInstance(speech.make_speech("xai", "k", "eve"), speech.GrokSpeech)
        self.assertIsInstance(speech.make_speech("windows", "", "auto"), speech.WindowsSpeech)
        self.assertEqual(speech.make_speech("gemini", "k", "openai-quatsch").voice, speech.TTS_VOICE)


class Samples(unittest.TestCase):
    def setUp(self):
        self.folder = Path(tempfile.mkdtemp(prefix="hoerproben-"))
        self.store = samples.SampleStore(self.folder)
        self.catalog = voices.all_voices(windows=[])

    def test_plan_only_providers_with_key(self):
        plan = samples.missing(self.store, self.catalog, {voices.GEMINI})
        self.assertEqual({v.provider for v in plan}, {voices.GEMINI})
        self.assertEqual(len(plan), len(voices.GEMINI_VOICES))

    def test_saved_and_failed_leave_the_plan(self):
        zephyr, puck = voices.find("gemini:Zephyr"), voices.find("gemini:Puck")
        path = self.store.save(zephyr, b"\x01\x00" * 6000)
        self.assertEqual(path, self.folder / "gemini" / "Zephyr.wav")
        self.store.failed(puck)
        plan = samples.missing(self.store, self.catalog, {voices.GEMINI})
        self.assertNotIn(zephyr, plan)
        self.assertIn(puck, plan)  # einmal gescheitert: beim nächsten Start noch einmal
        self.store.failed(puck)
        self.assertNotIn(puck, samples.missing(samples.SampleStore(self.folder), self.catalog, {voices.GEMINI}))
        self.assertIn(puck, samples.missing(self.store, self.catalog, {voices.GEMINI}, include_failed=True))

    def test_file_names(self):
        self.assertEqual(samples.file_name("coral"), "coral.wav")
        odd = samples.file_name("sapi:HKEY_LOCAL_MACHINE\\SOFTWARE\\Voices\\Hedda")
        self.assertTrue(odd.endswith(".wav"))
        self.assertNotIn("\\", odd)
        self.assertNotIn(":", odd)

    def test_fetch_in_background(self):
        ctx = make_ctx()
        calls = []

        def synthesize(provider, key, name, text, style, stopped):
            calls.append((provider, name, key))
            return b"\x02\x00" * 12000
        manager = samples.Samples(ctx.nova, self.folder, synthesize)
        seen = []
        manager.changed.connect(seen.append)
        voice = voices.find("gemini:Kore")
        manager.fetch(voice)
        self.assertTrue(wait_for(lambda: seen))
        self.assertEqual(seen, ["gemini:Kore"])
        self.assertTrue(manager.has(voice))
        self.assertEqual(calls, [("gemini", "Kore", "test")])
        manager.fetch(voices.find("openai:coral"))  # ohne OpenAI-Key: nichts
        self.assertFalse(manager.busy)

    def test_cancel(self):
        ctx = make_ctx()
        gate = threading.Event()

        def synthesize(*_args):
            gate.wait(2)
            return b"\x02\x00" * 12000
        manager = samples.Samples(ctx.nova, self.folder, synthesize)
        manager._enqueue(voices.all_voices(windows=[])[:5])
        manager.cancel()
        gate.set()
        manager.wait(3)
        self.assertLessEqual(len(list((self.folder / "gemini").glob("*.wav"))) if (self.folder / "gemini").exists() else 0, 1)


class HoldKeyMachine(unittest.TestCase):
    def test_tap_is_ignored(self):
        machine = ptt.HoldKey(min_hold=0.25)
        self.assertEqual(machine.feed(True, 0.0), [])
        self.assertEqual(machine.feed(False, 0.1), ["tap"])
        self.assertEqual(machine.state, machine.IDLE)

    def test_hold_and_release(self):
        machine = ptt.HoldKey(min_hold=0.25)
        events = []
        for now, down in ((0.0, True), (0.1, True), (0.3, True), (1.0, True), (1.2, False), (1.3, False)):
            events += machine.feed(down, now)
        self.assertEqual(events, ["start", "stop"])

    def test_stuck_key(self):
        machine = ptt.HoldKey(min_hold=0.1, max_hold=1.0)
        events = []
        for now in (0.0, 0.2, 1.5, 2.0):
            events += machine.feed(True, now)
        self.assertEqual(events, ["start", "stop"])
        self.assertEqual(machine.feed(True, 3.0), [])  # erst loslassen
        machine.feed(False, 3.1)
        self.assertEqual(machine.state, machine.IDLE)

    def test_key_codes(self):
        self.assertEqual(ptt.key_code("F9"), 0x78)
        self.assertEqual(ptt.key_code("space"), 0x20)
        self.assertEqual(ptt.key_code("k"), ord("K"))
        self.assertIsNone(ptt.key_code("ctrl+alt+n"))

    def test_watcher_with_fake_key(self):
        app()
        state = {"down": False}
        watcher = ptt.KeyWatcher(poll=lambda _code: state["down"])
        events = []
        watcher.pressed.connect(lambda: events.append("pressed"))
        watcher.released.connect(lambda: events.append("released"))
        self.assertTrue(watcher.start("f9"))
        state["down"] = True
        self.assertTrue(wait_for(lambda: "pressed" in events))
        state["down"] = False
        self.assertTrue(wait_for(lambda: "released" in events))
        watcher.stop()
        self.assertEqual(events, ["pressed", "released"])

    def test_no_real_key_on_linux(self):
        import sys
        if sys.platform != "win32":
            self.assertFalse(ptt.KeyWatcher().start("f9"))

    def test_silence_gate(self):
        gate = ptt.SilenceGate(silence=1.0)
        for i in range(3):
            gate.feed(100.0, i * 0.1)
        self.assertFalse(gate.spoke)
        gate.feed(5000.0, 0.5)
        self.assertTrue(gate.spoke)
        self.assertFalse(gate.finished(1.0))
        self.assertTrue(gate.finished(1.6))


class Recording(unittest.TestCase):
    def make(self, text="Hallo Nova"):
        app()
        mics = []

        def make_mic(on_chunk, device):
            mics.append(FakeMic(on_chunk, device))
            return mics[-1]
        recorder = ptt.Recorder(key_source=lambda: "k", transcribe=lambda wav: FakeWorker(text, wav), make_mic=make_mic)
        return recorder, mics

    def test_hold_record_and_send(self):
        recorder, mics = self.make()
        states, done = [], []
        recorder.state.connect(states.append)
        recorder.done.connect(done.append)
        self.assertTrue(recorder.start())
        self.assertTrue(mics[0].is_open)
        for chunk in (QUIET, QUIET, QUIET, LOUD, LOUD):
            mics[0].on_chunk(chunk)
        recorder.stop()
        self.assertFalse(mics[0].is_open)  # das Mikro ist sofort wieder zu
        self.assertEqual(states, [True, False])
        self.assertEqual(done, ["Hallo Nova"])

    def test_silence_sends_nothing(self):
        recorder, mics = self.make()
        done, failed = [], []
        recorder.done.connect(done.append)
        recorder.failed.connect(failed.append)
        recorder.start()
        for _ in range(6):
            mics[0].on_chunk(QUIET)
        recorder.stop()
        self.assertEqual(done, [])
        self.assertEqual(failed, ["Ich habe nichts gehört."])

    def test_partial_transcript(self):
        recorder, mics = self.make("Hallo")
        partial = []
        recorder.partial.connect(partial.append)
        recorder.start()
        for chunk in (QUIET, QUIET, QUIET, LOUD):
            mics[0].on_chunk(chunk)
        recorder._show_partial(time.monotonic())
        self.assertEqual(partial, ["Hallo"])
        recorder.stop(send=False)

    def test_without_key(self):
        recorder = ptt.Recorder(key_source=lambda: "", make_mic=lambda *a: self.fail("kein Mikro ohne Key"))
        failed = []
        recorder.failed.connect(failed.append)
        self.assertFalse(recorder.start())
        self.assertTrue(failed)


class Hub(unittest.TestCase):
    def setUp(self):
        self.ctx = make_ctx()
        self.hub = self.ctx.nova.voice
        self.mics = []

        def make_mic(on_chunk, device):
            self.mics.append(FakeMic(on_chunk, device))
            return self.mics[-1]
        self.hub.recorder.make_mic = make_mic
        self.hub.recorder.transcribe = lambda wav: FakeWorker("Wie spät ist es?", wav)

    def test_interface(self):
        for name in ("start", "stop", "begin_answer", "finish_answer", "silence", "level", "mic_enabled", "set_mic_enabled",
                     "toggle_dictation", "talk", "live_wanted", "start_live", "samples", "speaking_changed", "ptt_partial",
                     "ptt_done", "ptt_state", "mic_changed"):
            self.assertTrue(hasattr(self.hub, name), name)

    def test_nothing_real_in_tests(self):
        self.ctx.config.set("nova.speak", True)
        if audio.sounddevice() is None:
            self.assertIsNone(self.hub.begin_answer())
            self.assertFalse(self.hub.live_wanted())
            self.assertFalse(self.hub.live_available())
        self.assertEqual(self.hub.level(), 0.0)

    def test_hold_to_talk(self):
        states, done = [], []
        self.hub.ptt_state.connect(states.append)
        self.hub.ptt_done.connect(done.append)
        self.hub.hold_started()
        for chunk in (QUIET, QUIET, QUIET, LOUD, LOUD):
            self.mics[0].on_chunk(chunk)
        self.hub.hold_stopped()
        self.assertEqual(states, [True, False])
        self.assertEqual(done, ["Wie spät ist es?"])

    def test_mic_off_means_no_listening(self):
        changed = []
        self.hub.mic_changed.connect(changed.append)
        self.hub.set_mic_enabled(False)
        self.assertEqual(changed, [False])
        self.hub.hold_started()
        self.assertEqual(self.mics, [])
        self.hub.set_mic_enabled(True)
        self.assertTrue(self.hub.mic_enabled())

    def test_live_events_reach_the_panel(self):
        steps, tasks = [], []
        self.ctx.nova.step.connect(steps.append)
        self.ctx.nova.tasks_changed.connect(tasks.append)
        self.hub._live_event("step", {"id": "1"})
        self.hub._live_event("tasks", {"title": "x", "items": []})
        self.hub._live_event("unbekannt", {})
        self.assertEqual(steps, [{"id": "1"}])
        self.assertEqual(len(tasks), 1)

    def test_end_live_writes_chat(self):
        finished = []
        self.ctx.nova.finished.connect(finished.append)
        self.ctx.nova.api_key = lambda: ""  # kein Titel, keine Zusammenfassung: nichts geht ins Netz
        self.ctx.nova.live = object()
        self.ctx.nova.end_live("Hallo", "Hallo zurück")
        self.assertIsNone(self.ctx.nova.live)
        self.assertEqual([m["text"] for m in self.ctx.nova.log.chat["messages"]][-2:], ["Hallo", "Hallo zurück"])
        self.assertEqual(finished[-1]["answer"], "Hallo zurück")


class WakeWord(unittest.TestCase):
    def test_phrase_in_text(self):
        self.assertTrue(wake.contains_phrase("hey nova wie spät ist es", "nova"))
        self.assertTrue(wake.contains_phrase("Nova!", "Nova"))
        self.assertFalse(wake.contains_phrase("novalis las vor", "nova"))
        self.assertFalse(wake.contains_phrase("", "nova"))
        self.assertTrue(wake.contains_phrase("also hallo nova bitte", "hallo nova"))
        self.assertFalse(wake.contains_phrase("hallo du nova", "hallo nova"))

    def test_model_folder_and_problem(self):
        data = Path(tempfile.mkdtemp(prefix="vosk-"))
        self.assertFalse(wake.model_ready(data))
        (wake.model_folder(data) / "am").mkdir(parents=True)
        self.assertTrue(wake.model_ready(data))
        self.assertTrue(wake.problem(Path(tempfile.mkdtemp())))  # hier fehlt etwas: Ton, Vosk oder Modell

    def test_unsafe_archive(self):
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w") as archive:
            archive.writestr("../boese.txt", "x")
        target = Path(tempfile.mkdtemp())
        with zipfile.ZipFile(buffer) as archive, self.assertRaises(ValueError):
            wake.safe_extract(archive, target)

    def test_bluetooth_mics(self):
        names = ["Headset (Bose QC Hands-Free)", "Mikrofonarray (Realtek)"]
        self.assertEqual(audio.wake_mic(names, names[0]), ("Mikrofonarray (Realtek)", "Mikrofonarray (Realtek)"))
        self.assertEqual(audio.wake_mic(names[:1], names[0])[0], None)
        self.assertEqual(audio.choose_mic(names, names[0]), "Mikrofonarray (Realtek)")
        self.assertEqual(audio.choose_mic(names, names[1]), "")


class Live(unittest.TestCase):
    def test_service_speaks_voice(self):
        self.assertTrue(live.speaks(live.GeminiLive, ("gemini", "Kore")))
        self.assertTrue(live.speaks(live.RealtimeTalk, ("openai", "marin")))
        self.assertFalse(live.speaks(live.RealtimeTalk, ("openai", "fable")))  # nur fürs Vorlesen
        self.assertFalse(live.speaks(live.GeminiLive, ("openai", "coral")))
        self.assertTrue(live.speaks(live.GrokTalk, ("xai", "eve")))

    def test_service_for_provider(self):
        ctx = make_ctx()
        found = live.live_for(ctx.nova)
        self.assertEqual(found, (live.GeminiLive, "test"))

    def test_turns(self):
        turns = live.Turns(idle=5, first_word=2)
        self.assertTrue(turns.ready(0.0))
        self.assertFalse(turns.ready(0.1))
        self.assertTrue(turns.over(2.5))  # niemand sagt etwas
        turns.user_spoke()
        self.assertFalse(turns.over(10))
        turns.answered()
        turns.ready(10)
        self.assertFalse(turns.over(14))
        self.assertTrue(turns.over(15.5))

    def test_turns_without_follow_up(self):
        turns = live.Turns(idle=5, first_word=2, follow_up=False)
        self.assertFalse(turns.done())  # vor der ersten Antwort hört Nova zu
        turns.user_spoke()
        turns.answered()
        self.assertTrue(turns.done())  # danach endet das Gespräch
        self.assertFalse(live.Turns(idle=5, follow_up=True).done())

    def test_listen_after_answer_setting(self):
        ctx = make_ctx()
        self.assertTrue(live.GrokTalk(ctx.nova, "k", []).listen_after_answer())
        ctx.config.set("nova.listen_after_answer", False)
        self.assertFalse(live.GrokTalk(ctx.nova, "k", []).listen_after_answer())

    def test_mute_in_conversation(self):
        ctx = make_ctx()
        talk = live.GrokTalk(ctx.nova, "k", [])
        talk.turns = live.Turns(idle=5, first_word=2)
        talk.turns.ready(0.0)
        talk.set_muted(True)
        self.assertTrue(talk.muted)
        talk.open_mic()  # stumm: das Mikro bleibt zu
        self.assertIsNone(talk.microphone)
        talk.set_muted(False)
        self.assertFalse(talk.muted)
        self.assertTrue(talk.turns.ready(1.0))  # wieder an: die Wartezeit beginnt von vorn

    def test_voice_keeps_conversation_open(self):
        turns = live.Turns(idle=5, first_word=2)
        turns.ready(0.0)
        turns.heard_voice(1.9)  # man redet noch, der Dienst hat nichts mitgeschrieben
        self.assertFalse(turns.over(3.0))
        self.assertTrue(turns.over(4.0))

    def test_each_turn_gets_own_bubble(self):
        ctx = make_ctx()
        talk = live.GrokTalk(ctx.nova, "k", [])
        turns = []
        talk.turn_done.connect(lambda: turns.append(1))
        talk.add_heard("Hallo, wie geht es dir?")
        talk.add_answer("Gut!")
        talk.end_turn()
        talk.add_heard("Und dir?")
        self.assertEqual(turns, [1])
        self.assertEqual(talk.all_exchanges(), [("Hallo, wie geht es dir?", "Gut!"), ("Und dir?", "")])
        ctx.nova.live = talk
        ctx.nova.end_live(talk.heard_text, talk.answer, talk.all_exchanges())
        self.assertEqual([m["text"] for m in ctx.nova.log.messages][-3:], ["Hallo, wie geht es dir?", "Gut!", "Und dir?"])

    def test_chime(self):
        from core.nova.voice import audio
        start, end = audio.chime("start", 24000), audio.chime("end", 24000)
        self.assertEqual(len(start), len(end))
        self.assertGreater(len(start), 4000)

    def test_xai_voices_from_api(self):
        from unittest import mock
        answers = {"/tts/voices": {"voices": [{"voice_id": "eve", "name": "Eve"}, {"voice_id": "nova2", "name": "Nova2"}]},
                   "/custom-voices?limit=1000": {"voices": [{"voice_id": "ab12cd34", "name": "Claudia"}]}}
        with mock.patch.object(voices, "_get_json", side_effect=lambda path, key, timeout: answers[path]):
            found = voices.fetch_xai_voices("k")
        try:
            voices.remember_xai(found)
            self.assertIn("ab12cd34", voices.catalog(voices.XAI))
            claudia = voices.find("xai:ab12cd34")
            self.assertEqual(claudia.title, "Claudia")
            self.assertEqual(voices.parse_voice("ab12cd34", voices.XAI), ("xai", "ab12cd34"))
            self.assertIn("nova2", voices.catalog(voices.XAI))
        finally:
            voices.remember_xai([])
        self.assertNotIn("ab12cd34", voices.catalog(voices.XAI))

    def test_live_models(self):
        self.assertEqual(live.live_models(None)[0], live.LIVE_DEFAULT_MODEL)
        self.assertEqual(live.live_models("gemini-2.0-flash-live-001")[0], live.LIVE_DEFAULT_MODEL)

    def test_grok_session_names_voice(self):
        ctx = make_ctx()
        ctx.config.set("nova.voice", "xai:rex")
        talk = live.GrokTalk(ctx.nova, "k", [])
        config = talk.session_config()
        self.assertEqual(config["voice"], "rex")
        self.assertEqual(config["audio"]["output"]["voice"], "rex")
        self.assertNotIn("transcription", config["audio"]["input"])


class Grid(unittest.TestCase):
    def test_filter_search_and_choose(self):
        from ui.nova.voice_grid import ALL, VoiceGrid, matches
        coral = voices.find("openai:coral")
        self.assertTrue(matches(coral, ALL, "warm"))
        self.assertTrue(matches(coral, voices.OPENAI, "cor"))
        self.assertFalse(matches(coral, voices.GEMINI, ""))
        ctx = make_ctx()
        ctx.nova.voice.samples.store = samples.SampleStore(Path(tempfile.mkdtemp()))
        grid = VoiceGrid(ctx)
        self.assertEqual(grid.provider, voices.GEMINI)
        self.assertEqual(len(grid.cards), len(voices.GEMINI_VOICES))
        grid._filtered(voices.OPENAI)
        self.assertEqual({card.voice.provider for card in grid.cards}, {voices.OPENAI})
        grid.choose(coral)
        self.assertEqual(ctx.config.get("nova.voice"), "openai:coral")
        self.assertEqual(ctx.config.get("nova.voice_provider"), "openai")
        active = [card for card in grid.cards if card.active]
        self.assertEqual([card.voice.key for card in active], ["openai:coral"])
        grid.search.setText("zzz")
        self.assertEqual(grid.cards, [])
        self.assertTrue(grid.empty.isVisibleTo(grid))


if __name__ == "__main__":
    unittest.main()
