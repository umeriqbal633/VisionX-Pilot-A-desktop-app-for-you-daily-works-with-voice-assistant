"""Hears "Hey VisionX" on this PC, with the speech recogniser built into Windows.

Free, offline, and nothing to download or train. The recogniser runs in a small hidden helper
process and only gets stretches with speech in them. It weighs the phrase against ordinary
dictation and words that sound alike, so normal talk has somewhere better to go.
"""
from __future__ import annotations

import base64
import re
import subprocess
import threading
from dataclasses import dataclass
from typing import Any

import numpy as np

# How dictation writes the phrase in other accents. Only at the start: "the VisionX team" isn't a call.
_SPELLED = re.compile(r"^(?:hey|hay|hi|k|kay|ok|okay|a) (?:vision|visions|version|listen) ?(?:x|ex|ax|axe|eggs|ecks|x's)\b",
                      re.IGNORECASE)

# One line of base64 sound in (16 kHz, 16 bit, mono), one line out: "<kind>|<confidence>|<words>".
_HELPER = r'''
$ErrorActionPreference = "Stop"
Add-Type -AssemblyName System.Speech
$us = New-Object System.Globalization.CultureInfo "en-US"
$ear = New-Object System.Speech.Recognition.SpeechRecognitionEngine $us
try { $ear.UpdateRecognizerSetting("AdaptationOn", 0) } catch { }
function Add-Rule($kind, $phrases, $more) {
  $list = New-Object System.Speech.Recognition.Choices
  foreach ($p in $phrases) { $list.Add([string[]]@($p)) }
  $rule = New-Object System.Speech.Recognition.GrammarBuilder
  $rule.Culture = $us
  $rule.Append($list)
  if ($more) { $rule.AppendDictation() }
  $grammar = New-Object System.Speech.Recognition.Grammar $rule
  $grammar.Name = $kind
  $ear.LoadGrammar($grammar)
}
$call = @("hey vision x", "hey vision ex", "hey visionx")
Add-Rule "bare" $call $false
Add-Rule "more" $call $true
Add-Rule "other" @("hey vision", "vision", "hey", "television", "hey siri", "hey google", "hey listen",
  "his vision", "the vision is", "division", "a vision", "hey victor", "hey vincent", "decision",
  "hey this is", "provision", "revision", "supervision", "hey mission") $false
$talk = New-Object System.Speech.Recognition.DictationGrammar
$talk.Name = "other"
$ear.LoadGrammar($talk)
$format = New-Object System.Speech.AudioFormat.SpeechAudioFormatInfo 16000, ([System.Speech.AudioFormat.AudioBitsPerSample]::Sixteen), ([System.Speech.AudioFormat.AudioChannel]::Mono)
[Console]::Out.WriteLine("ready"); [Console]::Out.Flush()
while ($null -ne ($line = [Console]::In.ReadLine())) {
  $answer = "none|0|"
  try {
    $sound = New-Object System.IO.MemoryStream (,[Convert]::FromBase64String($line))
    $ear.SetInputToAudioStream($sound, $format)
    $heard = $ear.Recognize()
    if ($heard) {
      $sure = $heard.Confidence
      if ($heard.Words.Count -gt 3) {
        $sure = 1.0
        for ($i = 0; $i -lt 3; $i++) { $sure = [Math]::Min($sure, $heard.Words[$i].Confidence) }
      }
      $answer = $heard.Grammar.Name + "|" + $sure.ToString([System.Globalization.CultureInfo]::InvariantCulture) + "|" + $heard.Text
    }
  } catch { $answer = "none|0|" }
  [Console]::Out.WriteLine($answer); [Console]::Out.Flush()
}
'''


@dataclass(frozen=True)
class Call:
    """Someone said the phrase. alone = nothing followed it (yet)."""
    sure: float
    alone: bool


def understand(answer: str, threshold: float) -> Call | None:
    """The phrase in the recogniser's answer. With a Pakistani or Indian accent the "X" is often lost:
    a clear "hey vision" counts too (nobody says that to anyone else)."""
    kind, _, rest = answer.strip().partition("|")
    sure, _, words = rest.partition("|")
    try:
        confidence = float(sure)
    except ValueError:
        return None
    spelled = _SPELLED.match(words)
    short = words == "hey vision" and confidence >= 0.8
    if (kind not in ("bare", "more") and not spelled and not short) or confidence < threshold:
        return None
    alone = kind == "bare" or short or bool(spelled and spelled.end() == len(words))
    return Call(confidence, alone)


class WakeError(Exception):
    """Already phrased as one short sentence."""


class WakeWord:
    def __init__(self, threshold: float = 0.2, start: Any = None) -> None:
        self.threshold = threshold
        self._start_helper = start or self._start
        self._helper: Any = None
        self._failures = 0

    @staticmethod
    def _start() -> Any:
        return subprocess.Popen(["powershell.exe", "-NoLogo", "-NoProfile", "-NonInteractive", "-Command", _HELPER],
                                stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True,
                                encoding="utf-8", errors="replace", creationflags=subprocess.CREATE_NO_WINDOW)

    def _ask(self, line: str | None, seconds: float) -> str:
        """One answer from the helper; it is stopped if it hangs, so listening never blocks for good."""
        guard = threading.Timer(seconds, self.close)
        guard.daemon = True
        guard.start()
        try:
            if line is not None:
                self._helper.stdin.write(line + "\n")
                self._helper.stdin.flush()
            return self._helper.stdout.readline()
        except (OSError, ValueError, AttributeError):
            return ""
        finally:
            guard.cancel()

    def open(self) -> None:
        try:
            self._helper = self._start_helper()
        except OSError:
            self._helper = None
        if self._helper is None or not self._ask(None, 25.0).startswith("ready"):
            self.close()
            raise WakeError("Windows' English speech recogniser isn't available, so please use the hotkey. (Settings > "
                            "Time & language > Language & region > English (United States) > Speech adds it.)")

    def heard(self, audio: np.ndarray) -> Call | None:
        if self._helper is None:
            if self._failures >= 3:
                raise WakeError("The wake phrase stopped working, so please use the hotkey or restart VisionX.")
            self.open()
        answer = self._ask(base64.b64encode(audio.astype(np.int16).tobytes()).decode("ascii"), 8.0)
        if not answer:
            self._failures += 1
            self.close()
            return None
        self._failures = 0
        return understand(answer, self.threshold)

    def close(self) -> None:
        helper, self._helper = self._helper, None
        if helper is not None:
            try:
                helper.kill()
            except Exception:
                pass
