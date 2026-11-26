"""音效：不依赖任何素材文件，纯 stdlib 现场合成 WAV，再交给系统播。

为什么不用 QtMultimedia：项目只装了 PySide6-Essentials（QtCore/Gui/Widgets），
QSoundEffect / QAudioSink 都在 Addons 里，为了几百毫秒的"嗒"多拉 150MB 不值得。

**音量是烘进波形里的**，不是播放时调的：MCI 的 waveaudio 设备不支持
`setaudio volume`（实测返回 MCIERR_UNSUPPORTED_FUNCTION = 261），winsound 更是
连这个接口都没有。所以每个音色都预渲染成一串"由轻到重"的变体，撞击越猛就取越靠后
的那一档 —— 响度和亮度一起变，这恰好也是真球撞击的听感（撞得越狠越脆越响）。

三层降级，任一层失败就往下掉，绝不把异常抛进主循环：
  1. Windows MCI（winmm）：每个变体开 3 个 voice，可以叠着响 —— 开球那种十几颗球
     同时碰撞的场面，单声道会互相掐断；
  2. Windows winsound：一次只能放一个声音，简单但一定能出声；
  3. 静音（非 Windows 或都失败），游戏照常跑。
"""

from __future__ import annotations

import array
import io
import math
import os
import random
import tempfile
import wave

SR = 22050          # 采样率：22k 足够表现酚醛树脂球的撞击瞬态，数据量又小
BITS = 16

# 每个音色预渲染的档位数：越多越平滑，也越占体积（每档 2~10KB，可忽略）
HIT_STEPS = 8
CUSHION_STEPS = 5
CUE_STEPS = 3
MISCUE_STEPS = 3
POT_STEPS = 2


def _clamp(x: float) -> int:
    v = int(x * 32767.0)
    return 32767 if v > 32767 else (-32768 if v < -32768 else v)


def _render(freq: float, tau: float, noise: float, dur: float,
            amp: float, seed: int = 0, slide: float = 1.0) -> array.array:
    """一段"敲击"：指数衰减的正弦 + 一小撮白噪声当瞬态。

    slide < 1 时频率往下滑（落袋那种"咕咚"），= 1 就是纯音。
    """
    rnd = random.Random(seed)
    n = max(1, int(SR * dur))
    out = array.array("h", bytes(2 * n))
    phase = 0.0
    for i in range(n):
        t = i / SR
        f = freq * (1.0 + (slide - 1.0) * min(1.0, t / dur))
        phase += 2.0 * math.pi * f / SR
        s = math.sin(phase) * math.exp(-t / tau)
        if noise:
            # 噪声衰减得更快：只剩撞击那一瞬间的"嚓"
            s += rnd.uniform(-1.0, 1.0) * noise * math.exp(-t / (tau * 0.45))
        if i < 32:                      # 1.5ms 淡入，去掉方波边沿的"噗"
            s *= i / 32.0
        out[i] = _clamp(s * amp)
    return out


def _mix(*tracks: array.array) -> array.array:
    n = max(len(t) for t in tracks)
    out = array.array("h", bytes(2 * n))
    for i in range(n):
        s = sum(t[i] for t in tracks if i < len(t))
        out[i] = 32767 if s > 32767 else (-32768 if s < -32768 else s)
    return out


def _wav(samples: array.array) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(BITS // 8)
        w.setframerate(SR)
        w.writeframes(samples.tobytes())
    return buf.getvalue()


def build_bank(volume: float = 1.0) -> dict[str, list[bytes]]:
    """合成全部音色：{kind: [最轻 → 最重 的 wav 列表]}。

    volume 直接把总音量乘进振幅里 —— 见模块开头的说明。
    """
    v = max(0.0, min(1.0, volume))
    bank: dict[str, list[bytes]] = {}

    # 碰撞：越猛越高越亮越响
    hits = []
    for i in range(HIT_STEPS):
        t = i / (HIT_STEPS - 1)
        hits.append(_wav(_render(
            1400.0 + 2100.0 * t, 0.012 - 0.004 * t, 0.16 + 0.20 * t,
            0.048 - 0.015 * t, (0.10 + 0.86 * t ** 1.25) * v, seed=i)))
    bank["hit"] = hits

    # 库边：闷、低频、拖得比球球碰撞长
    cush = []
    for i in range(CUSHION_STEPS):
        t = i / (CUSHION_STEPS - 1)
        cush.append(_wav(_render(
            240.0 + 190.0 * t, 0.032 - 0.010 * t, 0.10 + 0.06 * t,
            0.100 - 0.020 * t, (0.20 + 0.52 * t ** 1.2) * v, seed=10 + i)))
    bank["cushion"] = cush

    # 落袋：低频下坠的"咚" + 一点球碰袋网的脆响
    pot = []
    for i in range(POT_STEPS):
        t = i / (POT_STEPS - 1)
        amp = (0.55 + 0.30 * t) * v
        pot.append(_wav(_mix(
            _render(150.0 + 40.0 * t, 0.070 - 0.010 * t, 0.16, 0.240 - 0.030 * t,
                    amp, seed=20 + i, slide=0.55),
            _render(640.0 + 180.0 * t, 0.018, 0.28, 0.060, amp * 0.55, seed=30 + i))))
    bank["pot"] = pot

    # 滑杆：杆头从球面上擦过去，是带调制的噪声，不是音调
    misc = []
    for i in range(MISCUE_STEPS):
        t = i / (MISCUE_STEPS - 1)
        misc.append(_wav(_render(
            420.0 + 260.0 * t, 0.055, 0.45 + 0.15 * t, 0.200,
            (0.45 + 0.45 * t) * v, seed=40 + i, slide=1.8)))
    bank["miscue"] = misc

    # 出杆：皮头轻点白球
    cue = []
    for i in range(CUE_STEPS):
        t = i / (CUE_STEPS - 1)
        cue.append(_wav(_render(
            820.0 + 260.0 * t, 0.010, 0.26 + 0.10 * t, 0.050,
            (0.16 + 0.22 * t) * v, seed=50 + i)))
    bank["cue"] = cue
    return bank


# ---------------------------------------------------------------- 后端
class _MciBackend:
    """Windows MCI：每个变体 3 个 voice，可以同时响。"""

    VOICES = 3

    def __init__(self, bank: dict[str, list[bytes]]):
        import ctypes

        self._mci = ctypes.windll.winmm.mciSendStringW
        self._alias: dict[str, list[str]] = {}
        self._rr: dict[str, int] = {}
        self._dir = tempfile.mkdtemp(prefix="snooker_sfx_")
        for kind, levels in bank.items():
            for li, data in enumerate(levels):
                path = os.path.join(self._dir, f"{kind}{li}.wav")
                with open(path, "wb") as f:
                    f.write(data)
                voices = []
                for v in range(self.VOICES):
                    alias = f"snk_{kind}{li}_{v}"
                    if self._send(f'open "{path}" type waveaudio alias {alias}') != 0:
                        raise RuntimeError(f"MCI 打不开 {path}")
                    voices.append(alias)
                self._alias[f"{kind}{li}"] = voices

    def _send(self, cmd: str) -> int:
        return self._mci(cmd, None, 0, 0)

    def play(self, key: str) -> None:
        voices = self._alias.get(key)
        if not voices:
            return
        kind = key[:_key_kind_len(key)]
        i = self._rr.get(kind, 0)
        self._rr[kind] = (i + 1) % len(voices)
        alias = voices[i]
        self._send(f"seek {alias} to start")
        self._send(f"play {alias}")

    def close(self) -> None:
        for voices in self._alias.values():
            for a in voices:
                self._send(f"close {a}")
        self._alias.clear()


def _key_kind_len(key: str) -> int:
    i = len(key)
    while i > 0 and key[i - 1].isdigit():
        i -= 1
    return i


class _WinsoundBackend:
    """winsound：一次只能放一个声音，但一定能出声。"""

    def __init__(self, bank: dict[str, list[bytes]]):
        import winsound

        self._winsound = winsound
        self._data = {f"{k}{i}": w for k, levels in bank.items()
                      for i, w in enumerate(levels)}

    def play(self, key: str) -> None:
        data = self._data.get(key)
        if data is None:
            return
        self._winsound.PlaySound(
            data,
            self._winsound.SND_MEMORY | self._winsound.SND_ASYNC
            | self._winsound.SND_NODEFAULT,
        )

    def close(self) -> None:
        try:
            self._winsound.PlaySound(None, self._winsound.SND_PURGE)
        except Exception:
            pass


class SoundBoard:
    """对外只有 play(kind, strength) 和 muted 两个开关。

    strength 用原始物理量传入：
      hit     —— 两球的法向相对速度（px/s，0~2300）
      cushion —— 撞库的法向速度（px/s）
      cue     —— 出杆力度（0~1）
      miscue  —— 出杆力度（0~1）
      pot     —— 忽略
    """

    STEPS = {"hit": HIT_STEPS, "cushion": CUSHION_STEPS, "pot": POT_STEPS,
             "miscue": MISCUE_STEPS, "cue": CUE_STEPS}

    def __init__(self, enabled: bool = True, volume: float = 0.8):
        self.enabled = False
        self.muted = False
        self.volume = volume
        self.kind = "off"
        self._last = 0.0          # 上次播放的时刻（秒），用于限流
        self._clock = 0.0
        self._backend = None
        if not enabled:
            return
        try:
            bank = build_bank(volume)
        except Exception:
            return
        for name, cls in (("mci", _MciBackend), ("winsound", _WinsoundBackend)):
            try:
                self._backend = cls(bank)
                self.kind = name
                self.enabled = True
                break
            except Exception:
                self._backend = None
        if self._backend is None:
            self.kind = "off"

    # ---- 限流：一次开球可能同帧撞十几下，全放出去就是噪音 ----
    MIN_GAP = 0.022
    MIN_GAP_POT = 0.09

    def tick(self, dt: float) -> None:
        self._clock += dt

    def play(self, kind: str, strength: float = 0.0) -> None:
        if not self.enabled or self.muted or self._backend is None:
            return
        gap = self.MIN_GAP_POT if kind == "pot" else self.MIN_GAP
        if self._clock - self._last < gap:
            return
        self._last = self._clock
        try:
            self._backend.play(f"{kind}{self.step_index(kind, strength)}")
        except Exception:
            # 播不出来不该影响打球
            pass

    @classmethod
    def step_index(cls, kind: str, strength: float) -> int:
        """把物理强度映射到"由轻到重"的档位。"""
        n = cls.STEPS.get(kind, 1) - 1
        if n <= 0:
            return 0
        if kind == "hit":
            v = max(0.0, min(1.0, strength / 1500.0)) ** 0.75
        elif kind == "cushion":
            v = max(0.0, min(1.0, strength / 900.0)) ** 0.8
        elif kind == "pot":
            return n
        else:
            v = max(0.0, min(1.0, strength))
        return int(round(n * v))

    def toggle_mute(self) -> bool:
        self.muted = not self.muted
        return self.muted

    def close(self) -> None:
        if self._backend is not None:
            try:
                self._backend.close()
            except Exception:
                pass
            self._backend = None
        self.enabled = False
