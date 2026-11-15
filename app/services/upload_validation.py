"""アップロードされた DOCX の検証（仕様書 5.1・13.1）。"""
from __future__ import annotations

import zipfile
from io import BytesIO

OLE_MAGIC = bytes.fromhex("D0CF11E0A1B11AE1")  # 旧 .doc やパスワード保護された DOCX
ZIP_MAGIC = b"PK\x03\x04"
MAX_ENTRIES = 2000
MAX_UNCOMPRESSED = 200 * 1024 * 1024
MAX_RATIO = 200


class UploadError(ValueError):
    pass


def validate_docx(filename: str, data: bytes, max_bytes: int) -> None:
    if not filename.lower().endswith(".docx"):
        raise UploadError("拡張子が .docx ではない。初期版は .docx のみ受け付ける")
    if not data:
        raise UploadError("ファイルが空")
    if len(data) > max_bytes:
        raise UploadError(f"ファイルサイズが上限（{max_bytes // 1024 // 1024}MB）を超えている")
    if data.startswith(OLE_MAGIC):
        raise UploadError("旧形式の .doc、またはパスワード保護された文書である。保護を解除した .docx を使うこと")
    if not data.startswith(ZIP_MAGIC):
        raise UploadError("DOCX（ZIP）形式ではない")
    try:
        with zipfile.ZipFile(BytesIO(data)) as zf:
            infos = zf.infolist()
            if len(infos) > MAX_ENTRIES:
                raise UploadError("ZIP内のファイル数が多すぎる")
            total = 0
            for info in infos:
                if info.flag_bits & 0x1:
                    raise UploadError("暗号化された ZIP エントリを含む")
                if info.filename.startswith("/") or ".." in info.filename.split("/"):
                    raise UploadError("不正なパスを含む")
                total += info.file_size
                if info.compress_size and info.file_size / info.compress_size > MAX_RATIO and info.file_size > 10 * 1024 * 1024:
                    raise UploadError("圧縮率が異常なエントリを含む")
            if total > MAX_UNCOMPRESSED:
                raise UploadError("展開後のサイズが大きすぎる")
            names = {i.filename for i in infos}
            if "[Content_Types].xml" not in names or "word/document.xml" not in names:
                raise UploadError("Word 文書の構造（word/document.xml）が見つからない")
            bad = zf.testzip()
            if bad:
                raise UploadError(f"破損したエントリがある: {bad}")
    except zipfile.BadZipFile as e:
        raise UploadError("ZIP として読み込めない（破損の可能性）") from e
