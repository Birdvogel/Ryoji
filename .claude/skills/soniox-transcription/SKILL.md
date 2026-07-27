---
name: soniox-transcription
description: 日本語・ドイツ語・スペイン語・英語(ja/de/es/en)の動画音声を
  Sonioxで文字起こし・翻訳する。Whisperの代わりに使い、字幕焼き込み工程に
  渡すSRT/トークンJSONを言語ペアごとに生成する。
  「文字起こし」「翻訳字幕」「多言語対応」に関する依頼があれば使う。
---

## 使い方
1. `SONIOX_API_KEY` が環境変数に設定されていることを確認する
2. 素材の元言語(ja/de/es/en)を台本またはファイル名から判定する
3. 出力したいターゲット言語(1つ以上)を指定する
4. scripts/soniox_transcribe.py を各ターゲット言語ごとに実行し、
   言語ペアごとにSRTを生成する(例: 元がja → de.srt / es.srt / en.srt)
5. 出力SRTを既存の字幕焼き込みステップ(ffmpeg subtitles フィルタ)に渡す

## 対応言語
- ja, de, es, en の4言語間はすべて相互に翻訳可能(1回の呼び出しにつき
  ターゲット言語は1つ)

## 注意
- APIキーの値は絶対にチャットに貼らない。「設定できたよ」とだけ報告する
- 使い終わったファイル/トランスクリプトはSonioxから削除する

---

## 実行例

スクリプトは Python 3.8+ の標準ライブラリのみで動作する(追加インストール不要)。

```bash
# 元が日本語の動画から、独・西・英の3言語ぶんの字幕を生成する
python scripts/soniox_transcribe.py video.mp4 --source ja --target de --out subs/de.srt
python scripts/soniox_transcribe.py video.mp4 --source ja --target es --out subs/es.srt
python scripts/soniox_transcribe.py video.mp4 --source ja --target en --out subs/en.srt

# 元が英語の音声を日本語字幕に
python scripts/soniox_transcribe.py talk.wav --source en --target ja

# 公開 URL を直接入力にすることもできる
python scripts/soniox_transcribe.py https://example.com/a.mp3 --source de --target ja
```

出力:
- `<out>`(既定は `<入力名>.<target>.srt`) … 焼き込み用 SRT
- `<out>.tokens.json` … 選択済みトークン(タイムスタンプ付き)。`--no-json` で抑止

`--source` と `--target` が同じ場合は翻訳せず、原文の文字起こしをそのまま SRT 化する。

### 字幕焼き込み(ffmpeg)への受け渡し

```bash
# 生成した de.srt を動画に焼き込む
ffmpeg -i video.mp4 -vf "subtitles=subs/de.srt" -c:a copy video.de.mp4
```

## 主なオプション
- `--source {ja,de,es,en}` 元言語のヒント(強く推奨)
- `--target {ja,de,es,en}` ターゲット言語(必須、1回に1つ)
- `--out PATH` 出力 SRT パス
- `--no-json` / `--json-out PATH` トークン JSON の抑止/パス指定
- `--model NAME` Soniox モデル名(既定 `stt-async-preview`。API 側の名称変更時に上書き)
- `--keep-remote` Soniox 上の一時ファイル/トランスクリプトを削除しない(既定は削除)
- `--max-chars` / `--max-gap-ms` / `--max-dur-ms` 字幕の分割調整

## 処理の流れ(内部)
1. ローカルファイルは `POST /v1/files` でアップロードし `file_id` を得る(URL 入力はそのまま `audio_url`)
2. `POST /v1/transcriptions` に `model` / `language_hints` / `translation`(`one_way`)を渡す
3. `GET /v1/transcriptions/{id}` を `completed` までポーリング
4. `GET /v1/transcriptions/{id}/transcript` でトークンを取得
5. 翻訳トークン(`translation_status == "translation"`)を選び、句読点・無音・行長・尺で
   キューに区切って SRT 化
6. 既定で `DELETE` によりリモートのトランスクリプト/ファイルを削除して後片付け
