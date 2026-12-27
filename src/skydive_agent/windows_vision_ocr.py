"""Local Windows OCR for synthetic 1280×720 fixtures. Keep returned words in memory."""
from __future__ import annotations

import io
import json
import os
import subprocess
import sys
import time
import unicodedata

from PIL import Image


_SIZE = (1280, 720)
# Only the fixed program goes on the command line. Pass binary PNG on stdin, not
# through the PowerShell text pipeline. The short-lived process owns all WinRT objects.
_SCRIPT = r"""
$ErrorActionPreference = 'Stop'
try {
    Add-Type -AssemblyName System.Runtime.WindowsRuntime
    $ocr = [Windows.Media.Ocr.OcrEngine,Windows.Foundation,ContentType=WindowsRuntime]
    $language = [Windows.Globalization.Language,Windows.Globalization,ContentType=WindowsRuntime]::new('en-US')
    $engine = $ocr::TryCreateFromLanguage($language)
    if (!$engine) { exit 2 }
    $decoderType = [Windows.Graphics.Imaging.BitmapDecoder,Windows.Graphics.Imaging,ContentType=WindowsRuntime]
    $bitmapType = [Windows.Graphics.Imaging.SoftwareBitmap,Windows.Graphics.Imaging,ContentType=WindowsRuntime]
    $resultType = [Windows.Media.Ocr.OcrResult,Windows.Foundation,ContentType=WindowsRuntime]
} catch { exit 2 }

# Select the one-argument AsTask<T>(IAsyncOperation<T>) overload.
$asTask = [System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
    $_.Name -eq 'AsTask' -and $_.GetGenericArguments().Count -eq 1 -and
    $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1'
}
function Wait-Result($operation, $type) {
    $task = $asTask.MakeGenericMethod($type).Invoke($null, @($operation))
    $task.GetAwaiter().GetResult()
}
$memory = [System.IO.MemoryStream]::new()
[Console]::OpenStandardInput().CopyTo($memory)
$memory.Position = 0
$stream = [System.IO.WindowsRuntimeStreamExtensions]::AsRandomAccessStream($memory)
$decoder = Wait-Result ($decoderType::CreateAsync($stream)) $decoderType
$bitmap = Wait-Result ($decoder.GetSoftwareBitmapAsync()) $bitmapType
$result = Wait-Result ($engine.RecognizeAsync($bitmap)) $resultType
$words = @(foreach ($line in $result.Lines) {
    foreach ($word in $line.Words) {
        $r = $word.BoundingRect
        @{text=$word.Text; box=[int[]]@([math]::Floor($r.X), [math]::Floor($r.Y),
            [math]::Ceiling($r.X+$r.Width), [math]::Ceiling($r.Y+$r.Height))}
    }
})
[Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false)
[Console]::Write((ConvertTo-Json -InputObject $words -Depth 4 -Compress))
"""


def _valid_word(word) -> bool:
    if not isinstance(word, dict) or word.keys() != {'text', 'box'}:
        return False
    text, box = word['text'], word['box']
    if (not isinstance(text, str) or not text.strip() or not isinstance(box, list)
            or len(box) != 4 or any(type(n) is not int for n in box)):
        return False
    left, top, right, bottom = box
    return 0 <= left < right <= _SIZE[0] and 0 <= top < bottom <= _SIZE[1]


def prepare(image: Image.Image):
    """Enhance bright lettering only on predominantly dark synthetic interfaces."""
    import numpy as np
    gray = np.asarray(image.convert('L'))
    if (gray < 90).mean() <= .5:
        return image, 'original'
    # Remove the local dark background with a separable 11-pixel minimum filter.
    low = gray
    for axis in (1, 0):
        padded = np.pad(low, ((5,5),(0,0)) if axis==0 else ((0,0),(5,5)),mode='edge')
        low = np.minimum.reduce([padded[j:j+gray.shape[0],:] if axis==0 else padded[:,j:j+gray.shape[1]]
                                 for j in range(11)])
    return Image.fromarray(255 - (gray-low)), 'bright_text'


def recognize(image: Image.Image) -> dict:
    """Recognize a native-size fixture without capturing a screen or writing the PNG."""
    start = time.perf_counter()

    def finish(status, words=None):
        return {'status': status, 'words': words if words is not None else [],
                'elapsed_ms': (time.perf_counter() - start) * 1000}

    if sys.platform != 'win32' or not os.environ.get('SystemRoot'):
        return finish('unavailable')
    if not isinstance(image, Image.Image) or image.size != _SIZE:
        return finish('failed')
    shell = os.path.join(os.environ['SystemRoot'], 'System32', 'WindowsPowerShell', 'v1.0', 'powershell.exe')
    try:
        png = io.BytesIO()
        rgb = image.convert('RGB')
        rgb.info.clear()  # No embedded metadata or orientation overrides.
        rgb.save(png, format='PNG')
        result = subprocess.run(
            [shell, '-NoProfile', '-NonInteractive', '-Mta', '-Command', _SCRIPT],
            input=png.getvalue(), stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            creationflags=subprocess.CREATE_NO_WINDOW, timeout=5)
        if result.returncode == 2:
            return finish('unavailable')
        if result.returncode != 0:
            return finish('failed')
        words = json.loads(result.stdout)
        if not isinstance(words, list) or not all(map(_valid_word, words)):
            return finish('failed')
        return finish('ok', words)
    except subprocess.TimeoutExpired:
        return finish('timeout')
    except (FileNotFoundError, PermissionError):
        return finish('unavailable')
    except (OSError, subprocess.SubprocessError, ValueError, TypeError, RecursionError):
        return finish('failed')


def _tokens(text):
    return unicodedata.normalize('NFKC', text).casefold().split()


def _adjacent(a, b):
    # Require left-to-right neighbors with substantial vertical overlap, not
    # separate controls on the same row or a wrap to the next line.
    height = min(a[3] - a[1], b[3] - b[1])
    overlap = min(a[3], b[3]) - max(a[1], b[1])
    return overlap * 2 >= height and 0 <= b[0] - a[2] <= height


def resolve(words: list[dict], label: str) -> tuple[str, list[int] | None]:
    """Return the center of exactly one adjacent phrase in OCR reading order."""
    tokens = _tokens(label) if isinstance(label, str) else []
    if not 1 <= len(tokens) <= 3 or not isinstance(words, list) or not all(map(_valid_word, words)):
        return 'not_found', None
    center = None
    for i in range(len(words) - len(tokens) + 1):
        phrase = words[i:i + len(tokens)]
        if any(_tokens(word['text']) != [token] for word, token in zip(phrase, tokens)):
            continue
        boxes = [word['box'] for word in phrase]
        if not all(_adjacent(a, b) for a, b in zip(boxes, boxes[1:])):
            continue
        if center is not None:
            return 'ambiguous', None
        center = [(boxes[0][0] + boxes[-1][2]) // 2,
                  (min(b[1] for b in boxes) + max(b[3] for b in boxes)) // 2]
    return ('ok', center) if center is not None else ('not_found', None)
