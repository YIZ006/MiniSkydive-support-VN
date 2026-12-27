"""Parity tests for the optional Rust scanner and frame acquisition."""
from unittest.mock import Mock
import sys
from pathlib import Path

import numpy as np
import pytest

from skydive_agent.actions import minecraft_fishing as fish
from skydive_agent.fishing_native import GameCamera, Scanner


@pytest.fixture
def scanner():
    if sys.platform != "win32" or not (Path(fish.__file__).parents[1]/"mini_fishing.dll").exists():
        pytest.skip("build the Windows fishing DLL first")
    return Scanner()


def water(n=0):
    image = np.full((240, 360, 4), [122, 70, 40, 255], np.uint8)
    crop = image[20:220, 30:270]
    for x in (110, 180)[:n]:
        crop[66:84,x:x+20,:3] = [165,159,167]
        crop[72:78,x:x+20,:3] = [23,10,170]
        crop[63:88,x+10:x+12,:3] = 10
    return crop


@pytest.mark.parametrize("n", [0,1,2])
def test_pitch_and_ambiguity(scanner, n):
    crop = water(n)
    if n == 2:
        with pytest.raises(fish.Uncertain):
            scanner.detect(crop)
    else:
        assert scanner.detect(crop) == (fish.find_float(crop[:,:,2::-1]), False)


@pytest.mark.parametrize("line", [True,False])
def test_dip(scanner, line):
    crop = water()
    crop[113:119,110:130,:3] = [116,57,82]
    crop[119:126,110:130,:3] = [162,106,88]
    if line:
        crop[77:113,121,:3] = 6
    lock = (120,75,20,13.4)
    assert scanner.detect(crop,lock) == (None, not line)
    assert fish.submerged(crop[:,:,2::-1],lock) == (not line)


def test_bad_layout(scanner):
    with pytest.raises(ValueError):
        scanner.detect(water()[:,::-1])
    assert scanner.detect(water(),(0,0,20,13.4)) == (None,False)


def test_randomized_parity(scanner):
    rng = np.random.default_rng(157)
    for _ in range(120):
        frame = water(1)
        w = rng.integers(1,5)
        frame = frame[::w]
        frame = np.roll(frame, rng.integers(-120,120), axis=1)
        assert scanner.detect(frame)[0] == fish.find_float(frame[:,:,2::-1])


def test_no_duplicate_acquisition():
    camera = GameCamera((0,0,20,20), native=False)
    camera.source = Mock()
    camera.source.poll_region.side_effect = [0,0,3]
    camera.raw = bytearray(range(100))
    assert camera.grab((2, 3, 6, 8)).shape == (5,4,4)
    assert camera.source.poll_region.call_count == 3
    assert camera.acquisitions == 1
    camera.close()


def test_access_loss_closes_and_falls_back():
    camera = GameCamera((0,0,20,20), native=False)
    source = camera.source = Mock()
    source.poll_region.side_effect = OSError("access lost")
    camera.raw = bytearray(1600)
    camera.fallback = Mock()
    region = (2,3,6,8)
    assert camera.grab(region) == camera.fallback.grab.return_value
    source.close.assert_called_once()
    assert camera.source is None and "lost" in camera.reason
    camera.close()

