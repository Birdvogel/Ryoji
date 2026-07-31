#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
FKKBEACH.mp4 → ドイツ語アフレコ・パイプライン（Mac ローカル実行用）

元動画の「BGM」「間（ま）」「発話の入りのタイミング」をそのまま保ったまま、
喋っている日本語の部分だけを、あなた自身の声のドイツ語に差し替えます。

工程（サブコマンド）:
  separate    demucs で声とBGMを分離
  transcribe  faster-whisper で元の日本語の発話区間(start/end)を抽出
  align       発話区間 × ドイツ語台本 → dub_plan.json を生成（← ここは目視で調整推奨）
  synthesize  XTTS v2 であなたの声を参照して各区間のドイツ語を合成
  build       各クリップを元のタイミングに配置し、BGMと再ミックス
  mux         元動画の映像にミックス音声を多重化 → 完成ファイル
  all         上記を順に全部実行

使い方の最短ルートは README.md を参照。まずは:
    python dub.py all --video /path/to/FKKBEACH.mp4

align のあと、必要なら work/dub_plan.json を手直しして
    python dub.py synthesize && python dub.py build && python dub.py mux
と続きだけ流し直せます。
"""

import argparse
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

# ---- 設定（必要に応じて調整） ---------------------------------------------

LANG = "de"                       # 合成する言語
WHISPER_LANG = "ja"               # 元動画の言語
SAMPLE_RATE = 44100               # 最終ミックスのサンプルレート
XTTS_MODEL = "tts_models/multilingual/multi-dataset/xtts_v2"

# 区間の内側に無音がこれ以上続いたら「間」として区間を割る秒数
# （faster-whisper の区間分けをそのまま使うので通常は触らなくてよい）
MAX_TEMPO = 1.6                   # クリップが長すぎる時の最大早回し（声質を保つ上限）
MIN_GAP = 0.06                    # 次のクリップとの最小すき間（秒）
VOICE_GAIN = 1.0                  # 合成声の音量倍率（BGMに対して。1.0=元の声のRMSに合わせる）

WORK = Path("work")               # 中間ファイル置き場

# ---------------------------------------------------------------------------


def run(cmd, **kw):
    print("＄ " + " ".join(str(c) for c in cmd))
    subprocess.run(cmd, check=True, **kw)


def need(binname):
    if shutil.which(binname) is None:
        sys.exit(f"[!] '{binname}' が見つかりません。README のセットアップを参照してください。")


def load_json(p):
    return json.loads(Path(p).read_text(encoding="utf-8"))


def dump_json(p, obj):
    Path(p).write_text(json.dumps(obj, ensure_ascii=False, indent=2), encoding="utf-8")


# ---- separate --------------------------------------------------------------

def cmd_separate(args):
    """demucs で vocals（声）と no_vocals（BGM）に分離する。"""
    need("ffmpeg")
    WORK.mkdir(exist_ok=True)
    audio = WORK / "original_audio.wav"
    run(["ffmpeg", "-y", "-i", args.video, "-vn",
         "-ar", str(SAMPLE_RATE), "-ac", "2", str(audio)])

    # demucs は out/<model>/<trackname>/{vocals,no_vocals}.wav を吐く
    run([sys.executable, "-m", "demucs", "--two-stems=vocals",
         "-o", str(WORK / "demucs"), str(audio)])

    stem_dir = next((WORK / "demucs").glob("*/original_audio"))
    shutil.copy(stem_dir / "vocals.wav", WORK / "vocals.wav")
    shutil.copy(stem_dir / "no_vocals.wav", WORK / "bgm.wav")
    print("[ok] work/vocals.wav（声）と work/bgm.wav（BGM）を作成")


# ---- transcribe ------------------------------------------------------------

def cmd_transcribe(args):
    """分離した声から日本語の発話区間 (start,end,text) を抽出する。"""
    from faster_whisper import WhisperModel

    model = WhisperModel(args.whisper_model, device="cpu", compute_type="int8")
    segments, _ = model.transcribe(
        str(WORK / "vocals.wav"),
        language=WHISPER_LANG,
        vad_filter=True,                 # 無音を跨がず、間で区間を割る
        word_timestamps=False,
    )
    segs = [{"start": round(s.start, 3), "end": round(s.end, 3),
             "ja": s.text.strip()} for s in segments]
    dump_json(WORK / "segments.json", segs)
    print(f"[ok] {len(segs)} 個の発話区間を work/segments.json に保存")
    for s in segs:
        print(f"  {s['start']:7.2f} – {s['end']:7.2f}  {s['ja']}")


# ---- align -----------------------------------------------------------------

def cmd_align(args):
    """
    発話区間とドイツ語台本を突き合わせ、編集可能な dub_plan.json を作る。
    行数と区間数が一致すれば 1:1。ずれる場合は比例配分して割り当て、
    review=True を立てるので dub_plan.json を目視・手直ししてください。
    """
    segs = load_json(WORK / "segments.json")
    lines = [ln.strip() for ln in Path(args.text).read_text(encoding="utf-8").splitlines()
             if ln.strip() and not ln.lstrip().startswith("#")]

    n_seg, n_line = len(segs), len(lines)
    review = n_seg != n_line
    plan = []
    if n_seg == n_line:
        for s, de in zip(segs, lines):
            plan.append({**s, "de": de})
    else:
        # 区間数に合わせてドイツ語行を比例配分（1区間に複数行が入ることもある）
        for i, s in enumerate(segs):
            lo = round(i * n_line / n_seg)
            hi = round((i + 1) * n_line / n_seg)
            de = " ".join(lines[lo:hi]).strip()
            plan.append({**s, "de": de})

    dump_json(WORK / "dub_plan.json", plan)
    print(f"[ok] work/dub_plan.json を作成（区間 {n_seg} / 台本 {n_line} 行）")
    if review:
        print("[!] 区間数と台本行数が一致しません。work/dub_plan.json の 'de' を")
        print("    目視で確認・手直ししてから synthesize に進んでください。")


# ---- synthesize ------------------------------------------------------------

def cmd_synthesize(args):
    """XTTS v2 で、あなたの声（vocals.wav）を参照して各区間のドイツ語を合成。"""
    import torch
    from TTS.api import TTS

    plan = load_json(WORK / "dub_plan.json")
    clips_dir = WORK / "clips"
    clips_dir.mkdir(exist_ok=True)

    speaker_ref = str(WORK / "vocals.wav")   # あなたの声＝話者リファレンス
    device = "cuda" if torch.cuda.is_available() else "cpu"
    tts = TTS(XTTS_MODEL).to(device)

    for i, seg in enumerate(plan):
        text = seg.get("de", "").strip()
        if not text:
            print(f"  [skip] 区間 {i}: ドイツ語が空")
            continue
        out = clips_dir / f"clip_{i:03d}.wav"
        tts.tts_to_file(text=text, speaker_wav=speaker_ref,
                        language=LANG, file_path=str(out))
        print(f"  [ok] 区間 {i}: {out.name}  «{text[:48]}…»")
    print("[ok] 合成クリップを work/clips/ に保存")


# ---- build -----------------------------------------------------------------

def _ffprobe_dur(path):
    out = subprocess.check_output(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration",
         "-of", "default=nk=1:nw=1", str(path)])
    return float(out.strip())


def _fit_clip(src, dst, target_dur):
    """クリップが枠(target_dur)より長ければ atempo で詰めて 44.1kHz mono に整える。"""
    dur = _ffprobe_dur(src)
    tempo = 1.0
    if target_dur > 0 and dur > target_dur:
        tempo = min(dur / target_dur, MAX_TEMPO)
    # atempo は 0.5–2.0 のみ。今回は上限 1.6 なので一段で足りる。
    af = f"atempo={tempo:.4f},aresample={SAMPLE_RATE}" if tempo > 1.001 else f"aresample={SAMPLE_RATE}"
    run(["ffmpeg", "-y", "-i", str(src), "-ac", "1", "-filter:a", af, str(dst)],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def cmd_build(args):
    """
    各ドイツ語クリップを『元の区間の開始位置』にそのまま置き、
    間（次の区間まで）は元通り残す。最後に BGM と再ミックスする。
    → これで BGM も間も入りのタイミングも元動画のまま保たれる。
    """
    import numpy as np
    import soundfile as sf

    plan = load_json(WORK / "dub_plan.json")
    bgm, sr = sf.read(WORK / "bgm.wav", always_2d=True)
    if sr != SAMPLE_RATE:
        sys.exit(f"[!] BGM の sr={sr} が想定と異なります。separate をやり直してください。")
    total = bgm.shape[0]
    voice = np.zeros((total, 1), dtype=np.float32)

    fitted = WORK / "fitted"
    fitted.mkdir(exist_ok=True)

    # 元の声のRMSを測って合成声の基準レベルにする（BGMへの馴染みを合わせる）
    vocals, _ = sf.read(WORK / "vocals.wav", always_2d=True)
    ref_rms = float(np.sqrt(np.mean(vocals[:, :1] ** 2)) + 1e-9)

    starts = [seg["start"] for seg in plan] + [total / SAMPLE_RATE]
    for i, seg in enumerate(plan):
        src = WORK / "clips" / f"clip_{i:03d}.wav"
        if not src.exists():
            continue
        # この区間が使える最大の長さ = 次の区間開始まで（間に食い込ませない）
        room = max(0.0, starts[i + 1] - seg["start"] - MIN_GAP)
        dst = fitted / f"fit_{i:03d}.wav"
        _fit_clip(src, dst, room)
        clip, _ = sf.read(dst, always_2d=True)
        clip = clip[:, :1].astype(np.float32)

        # 元の声のレベルに正規化
        rms = float(np.sqrt(np.mean(clip ** 2)) + 1e-9)
        clip *= (ref_rms / rms) * VOICE_GAIN

        pos = int(round(seg["start"] * SAMPLE_RATE))
        end = min(pos + clip.shape[0], total)
        voice[pos:end, 0] += clip[:end - pos, 0]

    # BGM（ステレオ）＋ 声（モノを両chへ）
    mix = bgm.copy()
    mix[:, 0] += voice[:, 0]
    if mix.shape[1] > 1:
        mix[:, 1] += voice[:, 0]

    peak = float(np.max(np.abs(mix)))
    if peak > 1.0:
        mix /= peak                        # クリッピング防止
    sf.write(WORK / "dubbed_audio.wav", mix, SAMPLE_RATE)
    print("[ok] work/dubbed_audio.wav を作成（ドイツ語声 + 元BGM）")


# ---- mux -------------------------------------------------------------------

def cmd_mux(args):
    """元動画の映像に、作ったドイツ語ミックス音声を貼り付けて書き出す。"""
    need("ffmpeg")
    out = args.out or str(Path(args.video).with_name(Path(args.video).stem + "_de.mp4"))
    run(["ffmpeg", "-y", "-i", args.video, "-i", str(WORK / "dubbed_audio.wav"),
         "-map", "0:v:0", "-map", "1:a:0",
         "-c:v", "copy", "-c:a", "aac", "-b:a", "256k",
         "-shortest", out])
    print(f"[ok] 完成: {out}")


# ---- all -------------------------------------------------------------------

def cmd_all(args):
    cmd_separate(args)
    cmd_transcribe(args)
    cmd_align(args)
    cmd_synthesize(args)
    cmd_build(args)
    cmd_mux(args)


# ---------------------------------------------------------------------------

def main():
    ap = argparse.ArgumentParser(description="FKKBEACH ドイツ語アフレコ・パイプライン")
    sub = ap.add_subparsers(dest="cmd", required=True)

    def add_video(p):
        p.add_argument("--video", default="FKKBEACH.mp4", help="元動画のパス")

    p = sub.add_parser("separate", help="声とBGMを分離"); add_video(p); p.set_defaults(fn=cmd_separate)
    p = sub.add_parser("transcribe", help="発話区間を抽出")
    p.add_argument("--whisper-model", default="large-v3", help="faster-whisper モデル名")
    p.set_defaults(fn=cmd_transcribe)
    p = sub.add_parser("align", help="区間×台本 → dub_plan.json")
    p.add_argument("--text", default="german_text.txt", help="ドイツ語台本ファイル")
    p.set_defaults(fn=cmd_align)
    p = sub.add_parser("synthesize", help="あなたの声でドイツ語合成"); p.set_defaults(fn=cmd_synthesize)
    p = sub.add_parser("build", help="タイミング配置＋BGM再ミックス"); p.set_defaults(fn=cmd_build)
    p = sub.add_parser("mux", help="映像に音声を多重化")
    add_video(p); p.add_argument("--out", default=None, help="出力パス"); p.set_defaults(fn=cmd_mux)
    p = sub.add_parser("all", help="全工程を順に実行")
    add_video(p)
    p.add_argument("--whisper-model", default="large-v3")
    p.add_argument("--text", default="german_text.txt")
    p.add_argument("--out", default=None)
    p.set_defaults(fn=cmd_all)

    args = ap.parse_args()
    args.fn(args)


if __name__ == "__main__":
    main()
