# FKKBEACH ドイツ語アフレコ・パイプライン（Mac用）

`FKKBEACH.mp4` の日本語の声だけを、**あなた自身の声のドイツ語**に差し替えます。
**BGM・間（ま）・発話の入りのタイミングは元動画のまま**保たれます。

このスクリプトはあなたの Mac 上でローカルに動きます。動画ファイルは外に送られません。

---

## 仕組み（6工程）

| 工程 | やること | 使うもの |
|------|----------|----------|
| `separate` | 音声を「声」と「BGM」に分離。BGMを丸ごと温存 | Demucs |
| `transcribe` | 元の日本語の発話区間（開始/終了）を抽出＝間の位置を把握 | faster-whisper |
| `align` | 発話区間とドイツ語台本を対応づけ `dub_plan.json` を作成 | — |
| `synthesize` | あなたの声を参照してドイツ語を合成（ボイスクローン） | XTTS v2 |
| `build` | 各クリップを**元の開始位置**に配置し、間を残してBGMと再ミックス | ffmpeg |
| `mux` | 元の映像にミックス音声を貼り付け → `FKKBEACH_de.mp4` | ffmpeg |

---

## セットアップ（初回のみ）

```bash
# 1) ffmpeg（音声処理・書き出しに必須）
brew install ffmpeg

# 2) Python 3.10 か 3.11 推奨（XTTS は 3.12+ で不安定なことがある）
python3.11 -m venv .venv
source .venv/bin/activate

# 3) 依存をインストール
cd dub
pip install --upgrade pip
pip install -r requirements.txt
```

> **Apple Silicon (M1/M2/M3):** そのまま CPU で動きます（数分〜十数分）。
> 初回は Demucs / Whisper / XTTS のモデルが自動ダウンロードされます（合計数GB）。

---

## 使い方

一番かんたん（全工程を一気に）:

```bash
python dub.py all --video /path/to/FKKBEACH.mp4
```

完成すると、元動画と同じ場所に `FKKBEACH_de.mp4` ができます。

### おすすめ: `align` の後で一度止めて確認する

台本の行数と、Whisper が検出した発話区間の数がズレると、機械割り当てになります。
そこだけ人の目で直すと仕上がりが安定します。

```bash
python dub.py separate  --video /path/to/FKKBEACH.mp4
python dub.py transcribe
python dub.py align

#  work/dub_plan.json を開いて、各区間の "de"（ドイツ語）が
#  元の "ja"（日本語）と対応しているか確認・手直しする。
#  start/end は元の区間なので基本いじらなくてOK。

python dub.py synthesize
python dub.py build
python dub.py mux --video /path/to/FKKBEACH.mp4
```

`dub_plan.json` の1区間はこんな形です:

```json
{ "start": 3.20, "end": 6.85, "ja": "人生で初めて…", "de": "Leute, ich war zum allerersten Mal ..." }
```

- `start` … その声を鳴らし始める位置（元の発話の入り＝タイミングを保つ核）
- `de` … ここに入れたドイツ語があなたの声で合成される
- 区間を分けたい/まとめたい時は、行を足したり `de` を空にしたりで調整可

---

## 調整ポイント（`dub.py` 冒頭の定数）

| 変数 | 既定 | 効果 |
|------|------|------|
| `MAX_TEMPO` | `1.6` | ドイツ語が枠に収まらない時の最大早回し。声質優先なら下げる |
| `MIN_GAP` | `0.06` | 次の発話との最小すき間（秒） |
| `VOICE_GAIN` | `1.0` | 合成声の音量。BGMに対して大きく/小さくしたい時に |

ドイツ語は日本語より長くなりがちです。枠に収まらない分は
`MAX_TEMPO` まで早回しして詰め、それでも溢れる場合のみ間へ少し食い込みます。
間を絶対に削りたくない場合は、その区間の `de` を短い言い回しに直すのが確実です。

---

## 声のクローンについて（ライセンス注意）

- 合成には **XTTS v2** を使います。参照音声は分離した**あなた自身の声**なので、
  本人の声・本人の動画という用途は問題ありません。
- ただし XTTS v2 のモデルは **Coqui Public Model License（非商用）** です。
  商用利用や、より高品質・自然なドイツ語が必要なら、**ElevenLabs** の
  Voice Cloning + Dubbing など商用APIへ `synthesize` 工程だけ差し替えるのが簡単です
  （`cmd_synthesize` を書き換えるだけ。前後の工程はそのまま使えます）。

---

## うまくいかない時

- **`ffmpeg が見つかりません`** → `brew install ffmpeg`
- **区間の切れ目が変** → `transcribe` の `--whisper-model` を `large-v3` に（既定）。
  それでもダメなら `work/segments.json` を手で直してから `align`。
- **声が BGM に埋もれる/浮く** → `VOICE_GAIN` を調整して `build` だけ流し直す。
- **一部だけ作り直したい** → 各工程は独立。該当の `work/…` を消して、その工程から再実行。
