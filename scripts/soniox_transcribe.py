#!/usr/bin/env python3
"""Soniox で音声/動画を文字起こし・翻訳し、字幕焼き込み用の SRT と
トークン JSON を生成するスタンドアロンスクリプト。

Whisper の代わりに使い、ja / de / es / en の 4 言語間で相互翻訳した
字幕を言語ペアごとに出力する。1 回の呼び出しにつきターゲット言語は 1 つ。

依存: Python 3.8+ の標準ライブラリのみ(外部パッケージ不要)。

使い方の例:
    export SONIOX_API_KEY=...        # 値はチャットに貼らない
    # 元が日本語の動画から、ドイツ語字幕(de.srt)を作る
    python scripts/soniox_transcribe.py video.mp4 --source ja --target de

    # 元が英語、スペイン語字幕を任意のパスに
    python scripts/soniox_transcribe.py talk.wav --source en --target es \
        --out out/es.srt

    # 公開 URL からでも可
    python scripts/soniox_transcribe.py https://example.com/a.mp3 \
        --source de --target ja

出力:
    <out>            SRT 字幕(--out で指定、既定は <入力>.<target>.srt)
    <out>.tokens.json  Soniox の生トークン(選択済み)。--no-json で抑止

REST フロー(https://api.soniox.com/v1、Authorization: Bearer <key>):
    1. POST /files            ローカルファイルをアップロード → file_id
    2. POST /transcriptions   file_id / audio_url, model, language_hints,
                              translation={"type":"one_way","target_language":..}
    3. GET  /transcriptions/{id}            status を completed までポーリング
    4. GET  /transcriptions/{id}/transcript  {text, tokens[]}
    5. DELETE /transcriptions/{id}, DELETE /files/{id}   後片付け

注意: 処理後は Soniox 側の一時ファイル/トランスクリプトを削除する
(既定で削除。残したい場合のみ --keep-remote)。
"""

from __future__ import annotations

import argparse
import io
import json
import mimetypes
import os
import sys
import time
import urllib.error
import urllib.request
import uuid

API_BASE = os.environ.get("SONIOX_API_BASE_URL", "https://api.soniox.com").rstrip("/")
# 対応言語(スキル仕様: ja / de / es / en の 4 言語間で相互翻訳可能)
SUPPORTED_LANGS = ("ja", "de", "es", "en")
# 既定の非同期モデル。API 側の名称が変わった場合は --model で上書きできる
# (例: "stt-async-v4")。
DEFAULT_MODEL = "stt-async-preview"
# 文末とみなす句読点(ラテン系 + 日本語/全角)
SENTENCE_ENDINGS = ".!?…。！？"


def log(msg: str) -> None:
    print(msg, file=sys.stderr, flush=True)


# --------------------------------------------------------------------------- #
# 最小限の HTTP ヘルパー(標準ライブラリのみ)
# --------------------------------------------------------------------------- #
def _request(method: str, url: str, api_key: str, *, data=None,
             headers=None, timeout=120):
    hdrs = {"Authorization": f"Bearer {api_key}"}
    if headers:
        hdrs.update(headers)
    req = urllib.request.Request(url, data=data, method=method, headers=hdrs)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            body = resp.read()
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", "replace")
        raise RuntimeError(
            f"Soniox API {method} {url} -> HTTP {exc.code}: {detail}"
        ) from None
    except urllib.error.URLError as exc:
        raise RuntimeError(f"Soniox API {method} {url} に接続できません: {exc.reason}") from None
    if not body:
        return {}
    return json.loads(body.decode("utf-8"))


def _multipart_upload(url: str, api_key: str, file_path: str):
    """1 ファイルの multipart/form-data アップロードを手組みで送信する。"""
    boundary = f"----soniox{uuid.uuid4().hex}"
    filename = os.path.basename(file_path)
    content_type = mimetypes.guess_type(filename)[0] or "application/octet-stream"
    with open(file_path, "rb") as fh:
        file_bytes = fh.read()

    buf = io.BytesIO()
    buf.write(f"--{boundary}\r\n".encode())
    buf.write(
        f'Content-Disposition: form-data; name="file"; filename="{filename}"\r\n'
        .encode()
    )
    buf.write(f"Content-Type: {content_type}\r\n\r\n".encode())
    buf.write(file_bytes)
    buf.write(f"\r\n--{boundary}--\r\n".encode())
    body = buf.getvalue()

    headers = {"Content-Type": f"multipart/form-data; boundary={boundary}"}
    return _request("POST", url, api_key, data=body, headers=headers, timeout=600)


# --------------------------------------------------------------------------- #
# Soniox のワークフロー
# --------------------------------------------------------------------------- #
def upload_file(api_key: str, file_path: str) -> str:
    log(f"アップロード中: {file_path}")
    resp = _multipart_upload(f"{API_BASE}/v1/files", api_key, file_path)
    file_id = resp.get("id")
    if not file_id:
        raise RuntimeError(f"アップロード応答に id がありません: {resp}")
    log(f"  file_id={file_id}")
    return file_id


def create_transcription(api_key: str, *, file_id=None, audio_url=None,
                         model: str, source: str | None,
                         target: str | None) -> str:
    payload: dict = {"model": model}
    if file_id:
        payload["file_id"] = file_id
    if audio_url:
        payload["audio_url"] = audio_url
    if source:
        payload["language_hints"] = [source]
    # ターゲットが元言語と異なるときだけ翻訳をリクエストする
    if target and target != source:
        payload["translation"] = {"type": "one_way", "target_language": target}

    data = json.dumps(payload).encode("utf-8")
    resp = _request(
        "POST", f"{API_BASE}/v1/transcriptions", api_key,
        data=data, headers={"Content-Type": "application/json"},
    )
    tid = resp.get("id")
    if not tid:
        raise RuntimeError(f"作成応答に id がありません: {resp}")
    log(f"トランスクリプション作成: id={tid} (model={model})")
    return tid


def wait_for_completion(api_key: str, tid: str, *, poll_sec=3.0,
                        timeout_sec=1800) -> None:
    url = f"{API_BASE}/v1/transcriptions/{tid}"
    deadline = time.monotonic() + timeout_sec
    while True:
        resp = _request("GET", url, api_key)
        status = resp.get("status")
        if status == "completed":
            log("  status=completed")
            return
        if status == "error":
            raise RuntimeError(
                f"文字起こし失敗: {resp.get('error_message') or resp}"
            )
        if time.monotonic() > deadline:
            raise RuntimeError(f"タイムアウト({timeout_sec}s、最終 status={status})")
        log(f"  status={status} … {poll_sec}s 待機")
        time.sleep(poll_sec)


def get_transcript(api_key: str, tid: str) -> dict:
    return _request("GET", f"{API_BASE}/v1/transcriptions/{tid}/transcript", api_key)


def delete_remote(api_key: str, *, transcription_id=None, file_id=None) -> None:
    for kind, rid in (("transcriptions", transcription_id), ("files", file_id)):
        if not rid:
            continue
        try:
            _request("DELETE", f"{API_BASE}/v1/{kind}/{rid}", api_key)
            log(f"削除: {kind}/{rid}")
        except RuntimeError as exc:
            log(f"警告: {kind}/{rid} の削除に失敗: {exc}")


# --------------------------------------------------------------------------- #
# トークン選択 & SRT 生成
# --------------------------------------------------------------------------- #
def select_tokens(tokens: list[dict], want_translation: bool) -> list[dict]:
    """翻訳リクエスト時は translation_status=="translation" のトークンを、
    それ以外は原文トークン("none"/"original")を返す。"""
    translated = [t for t in tokens if t.get("translation_status") == "translation"]
    if want_translation and translated:
        selected = translated
    else:
        selected = [t for t in tokens if t.get("translation_status") != "translation"]
    # タイムスタンプ順に整列(翻訳トークンは末尾にまとめて来る場合がある)
    selected = [t for t in selected if str(t.get("text", "")).strip() != ""]
    selected.sort(key=lambda t: (t.get("start_ms") or 0))
    return selected


def _fmt_ts(ms: int) -> str:
    ms = max(0, int(ms))
    h, ms = divmod(ms, 3_600_000)
    m, ms = divmod(ms, 60_000)
    s, ms = divmod(ms, 1_000)
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"


def build_cues(tokens: list[dict], *, max_chars: int, max_gap_ms: int,
               max_dur_ms: int) -> list[dict]:
    """トークンを字幕キューにまとめる。句読点・無音ギャップ・行長・尺で分割。"""
    cues: list[dict] = []
    cur: list[dict] = []

    def text_of(toks: list[dict]) -> str:
        return "".join(str(t.get("text", "")) for t in toks).strip()

    def flush() -> None:
        if not cur:
            return
        start = cur[0].get("start_ms") or 0
        end = cur[-1].get("end_ms") or start
        txt = text_of(cur)
        if txt:
            cues.append({"start_ms": start, "end_ms": end, "text": txt})
        cur.clear()

    for i, tok in enumerate(tokens):
        cur.append(tok)
        cur_text = text_of(cur)
        tok_text = str(tok.get("text", "")).rstrip()
        ends_sentence = tok_text[-1:] in SENTENCE_ENDINGS if tok_text else False

        cur_start = cur[0].get("start_ms") or 0
        cur_end = tok.get("end_ms") or cur_start
        too_long = len(cur_text) >= max_chars
        too_far = (cur_end - cur_start) >= max_dur_ms

        gap_break = False
        if i + 1 < len(tokens):
            nxt_start = tokens[i + 1].get("start_ms")
            if nxt_start is not None and (nxt_start - cur_end) > max_gap_ms:
                gap_break = True

        if ends_sentence or too_long or too_far or gap_break:
            flush()

    flush()
    return cues


def cues_to_srt(cues: list[dict]) -> str:
    out: list[str] = []
    for idx, cue in enumerate(cues, start=1):
        out.append(str(idx))
        out.append(f"{_fmt_ts(cue['start_ms'])} --> {_fmt_ts(cue['end_ms'])}")
        out.append(cue["text"])
        out.append("")
    return "\n".join(out) + "\n" if out else ""


# --------------------------------------------------------------------------- #
# CLI
# --------------------------------------------------------------------------- #
def parse_args(argv=None) -> argparse.Namespace:
    p = argparse.ArgumentParser(
        description="Soniox で文字起こし・翻訳し SRT / トークン JSON を生成する",
    )
    p.add_argument("input", help="ローカルの音声/動画ファイル、または公開 URL")
    p.add_argument("--source", choices=SUPPORTED_LANGS,
                   help="元言語のヒント(ja/de/es/en)。強く推奨")
    p.add_argument("--target", required=True, choices=SUPPORTED_LANGS,
                   help="ターゲット言語(ja/de/es/en)。1 回につき 1 つ")
    p.add_argument("--out", help="出力 SRT パス(既定: <入力名>.<target>.srt)")
    p.add_argument("--no-json", action="store_true",
                   help="トークン JSON を出力しない")
    p.add_argument("--json-out", help="トークン JSON の出力パス(既定: <out>.tokens.json)")
    p.add_argument("--model", default=DEFAULT_MODEL,
                   help=f"Soniox モデル名(既定: {DEFAULT_MODEL})")
    p.add_argument("--keep-remote", action="store_true",
                   help="Soniox 側のファイル/トランスクリプトを削除しない")
    p.add_argument("--max-chars", type=int, default=None,
                   help="1 キューの最大文字数(既定: ja=20, その他=42)")
    p.add_argument("--max-gap-ms", type=int, default=800,
                   help="この無音ギャップ(ms)超で分割(既定: 800)")
    p.add_argument("--max-dur-ms", type=int, default=6000,
                   help="1 キューの最大長さ ms(既定: 6000)")
    p.add_argument("--poll-sec", type=float, default=3.0)
    p.add_argument("--timeout-sec", type=int, default=1800)
    return p.parse_args(argv)


def main(argv=None) -> int:
    args = parse_args(argv)

    api_key = os.environ.get("SONIOX_API_KEY")
    if not api_key:
        log("エラー: 環境変数 SONIOX_API_KEY が未設定です。")
        return 2

    is_url = args.input.startswith("http://") or args.input.startswith("https://")
    if not is_url and not os.path.isfile(args.input):
        log(f"エラー: 入力が見つかりません: {args.input}")
        return 2

    out_path = args.out
    if not out_path:
        stem = "audio" if is_url else os.path.splitext(os.path.basename(args.input))[0]
        out_path = f"{stem}.{args.target}.srt"

    max_chars = args.max_chars
    if max_chars is None:
        max_chars = 20 if args.target == "ja" else 42

    file_id = None
    transcription_id = None
    try:
        if is_url:
            log(f"公開 URL を使用: {args.input}")
        else:
            file_id = upload_file(api_key, args.input)

        transcription_id = create_transcription(
            api_key,
            file_id=file_id,
            audio_url=args.input if is_url else None,
            model=args.model,
            source=args.source,
            target=args.target,
        )
        wait_for_completion(
            api_key, transcription_id,
            poll_sec=args.poll_sec, timeout_sec=args.timeout_sec,
        )
        transcript = get_transcript(api_key, transcription_id)
        tokens = transcript.get("tokens") or []
        if not tokens:
            log("警告: トークンが空でした。")

        want_translation = bool(args.source) and args.target != args.source
        selected = select_tokens(tokens, want_translation)
        if want_translation and not any(
            t.get("translation_status") == "translation" for t in tokens
        ):
            log(f"警告: 翻訳トークンが見つかりません。原文({args.target})を出力します。")

        cues = build_cues(
            selected,
            max_chars=max_chars,
            max_gap_ms=args.max_gap_ms,
            max_dur_ms=args.max_dur_ms,
        )
        srt = cues_to_srt(cues)

        out_dir = os.path.dirname(out_path)
        if out_dir:
            os.makedirs(out_dir, exist_ok=True)
        with open(out_path, "w", encoding="utf-8") as fh:
            fh.write(srt)
        log(f"SRT を書き出し: {out_path}（{len(cues)} キュー）")

        if not args.no_json:
            json_out = args.json_out or f"{out_path}.tokens.json"
            with open(json_out, "w", encoding="utf-8") as fh:
                json.dump(
                    {
                        "source": args.source,
                        "target": args.target,
                        "model": args.model,
                        "text": transcript.get("text", ""),
                        "tokens": selected,
                    },
                    fh, ensure_ascii=False, indent=2,
                )
            log(f"トークン JSON を書き出し: {json_out}")
    except RuntimeError as exc:
        log(f"エラー: {exc}")
        return 1
    finally:
        if not args.keep_remote:
            delete_remote(
                api_key,
                transcription_id=transcription_id,
                file_id=file_id,
            )

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
