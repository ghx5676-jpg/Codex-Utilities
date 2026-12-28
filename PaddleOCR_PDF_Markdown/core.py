"""与 GUI、网络 SDK 解耦的 PDF→Markdown 核心辅助逻辑。"""

from __future__ import annotations

import re
import os
import shutil
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable


@dataclass(frozen=True)
class ConversionOutcome:
    """单个 PDF 的转换结果。"""

    markdown_path: Path
    page_count: int
    image_count: int
    warnings: tuple[str, ...] = ()


def validate_pdf_paths(paths: Iterable[Path]) -> list[Path]:
    """校验并去重 PDF 路径，保持用户选择顺序。"""
    valid: list[Path] = []
    seen: set[str] = set()
    for item in paths:
        path = Path(item).expanduser()
        if path.suffix.lower() != ".pdf":
            raise ValueError(f"不是 PDF 文件：{path}")
        if not path.is_file():
            raise FileNotFoundError(f"找不到 PDF 文件：{path}")
        if path.stat().st_size <= 0:
            raise ValueError(f"PDF 文件为空：{path}")
        key = str(path.resolve()).casefold()
        if key not in seen:
            seen.add(key)
            valid.append(path.resolve())
    return valid


def safe_stem(name: str) -> str:
    """生成适用于 Windows/macOS/Linux 的安全文件名主体。"""
    value = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", name).strip(" .")
    value = re.sub(r"\s+", " ", value)
    if not value or value in {".", ".."}:
        value = "converted_document"
    reserved = {
        "CON", "PRN", "AUX", "NUL",
        *(f"COM{i}" for i in range(1, 10)),
        *(f"LPT{i}" for i in range(1, 10)),
    }
    if value.upper() in reserved:
        value = f"_{value}"
    return value[:120]


def choose_markdown_path(
    output_dir: Path,
    source_pdf: Path,
    reserved_paths: set[Path],
    overwrite: bool,
) -> Path:
    """确定输出文件名；批次内重名时追加序号，磁盘文件由调用方判断是否跳过。"""
    base = safe_stem(source_pdf.stem)
    candidate = output_dir / f"{base}.md"
    # 同一批次内，即使允许覆盖，也不能让两个不同 PDF 互相覆盖。
    if candidate.resolve() in reserved_paths:
        suffix = 2
        while True:
            candidate = output_dir / f"{base}_{suffix}.md"
            if candidate.resolve() not in reserved_paths:
                break
            suffix += 1
    reserved_paths.add(candidate.resolve())
    return candidate


def build_markdown_text(pages: Iterable[Any]) -> str:
    """按页拼接 SDK 返回的 Markdown 文本。"""
    parts: list[str] = []
    for page in pages:
        text = getattr(page, "markdown_text", "")
        if isinstance(text, str) and text.strip():
            parts.append(text.strip())
    return "\n\n".join(parts).strip()


def _safe_asset_name(original_name: str, page_number: int, index: int) -> str:
    name = Path(str(original_name).replace("\\", "/")).name
    suffix = Path(name).suffix.lower()
    if not re.fullmatch(r"\.[a-z0-9]{1,8}", suffix):
        suffix = ".png"
    stem = safe_stem(Path(name).stem or f"image_{index}")
    return f"page_{page_number:03d}_{index:03d}_{stem}{suffix}"


def _publish(source: Path, target: Path, overwrite: bool) -> None:
    if overwrite:
        source.replace(target)
    elif os.name == "nt":
        source.rename(target)  # Windows refuses to replace an existing file.
    else:
        os.link(source, target)
        source.unlink()


def _atomic_write_text(target: Path, content: str, overwrite: bool = True) -> None:
    """在目标目录创建临时文件，再原子替换目标文件。"""
    target.parent.mkdir(parents=True, exist_ok=True)
    temp_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            newline="\n",
            dir=target.parent,
            prefix=f".{target.name}.",
            suffix=".tmp",
            delete=False,
        ) as handle:
            temp_path = Path(handle.name)
            handle.write(content)
            handle.flush()
        _publish(temp_path, target, overwrite)
    except Exception:
        if temp_path is not None:
            try:
                temp_path.unlink(missing_ok=True)
            except OSError:
                pass
        raise


def save_document_result(
    client: Any,
    result: Any,
    markdown_path: Path,
    download_images: bool,
    overwrite: bool,
) -> ConversionOutcome:
    """将 SDK 文档解析结果保存为 Markdown，并尽可能下载其图片资源。

    Markdown 图片资源单独放入“文件名_assets”目录，使用相对路径引用。
    单张图片下载失败不会丢弃整份 Markdown，会回退为 API 返回的资源 URL。
    """
    pages = list(getattr(result, "pages", []) or [])
    if not pages:
        raise ValueError("API 返回结果中没有页面数据。")
    if markdown_path.exists() and not overwrite:
        raise FileExistsError(f"输出文件已存在，为防止覆盖已跳过：{markdown_path}")

    markdown_parts: list[str] = []
    warnings: list[str] = []
    saved_image_count = 0
    asset_dir = markdown_path.parent / f"{markdown_path.stem}_assets"

    for page_number, page in enumerate(pages, start=1):
        page_text = getattr(page, "markdown_text", "")
        if not isinstance(page_text, str):
            page_text = ""

        markdown_images = getattr(page, "markdown_images", {})
        if download_images and isinstance(markdown_images, dict) and markdown_images:
            for index, (original_ref, resource_url) in enumerate(
                markdown_images.items(), start=1
            ):
                if not isinstance(original_ref, str) or not isinstance(resource_url, str):
                    warnings.append(
                        f"第 {page_number} 页存在无法识别的图片资源条目，已跳过。"
                    )
                    continue
                if not resource_url.lower().startswith(("https://", "http://")):
                    warnings.append(
                        f"第 {page_number} 页图片资源不是 HTTP(S) 地址，已保留原引用。"
                    )
                    continue

                page_asset_dir = asset_dir / f"page_{page_number:03d}"
                download_dir = None
                asset_name = _safe_asset_name(original_ref, page_number, index)
                target_asset = page_asset_dir / asset_name
                if target_asset.exists() and not overwrite:
                    serial = 2
                    while target_asset.exists():
                        stem = Path(asset_name).stem
                        suffix = Path(asset_name).suffix
                        target_asset = page_asset_dir / f"{stem}_{serial}{suffix}"
                        serial += 1

                try:
                    # 只使用官方文档明确列出的 save_resource(url, destination) 参数。
                    page_asset_dir.mkdir(parents=True, exist_ok=True)
                    download_dir = Path(tempfile.mkdtemp(dir=page_asset_dir, prefix=".download_"))
                    returned_path = client.save_resource(resource_url, str(download_dir))
                    returned = Path(str(returned_path)) if returned_path else None
                    if returned is not None and returned.is_file():
                        downloaded_file = returned
                    elif returned is not None and (download_dir / returned).is_file():
                        downloaded_file = download_dir / returned
                    else:
                        downloaded_files = [item for item in download_dir.iterdir() if item.is_file()]
                        if not downloaded_files:
                            raise FileNotFoundError("SDK 未返回可识别的本地图片文件。")
                        downloaded_file = downloaded_files[0]

                    if downloaded_file.resolve().parent != download_dir.resolve() or downloaded_file.is_symlink():
                        raise ValueError("SDK 返回了下载目录以外的文件")
                    _publish(downloaded_file, target_asset, overwrite)
                    relative_ref = f"{asset_dir.name}/{page_asset_dir.name}/{target_asset.name}"
                    if original_ref in page_text:
                        page_text = page_text.replace(original_ref, relative_ref)
                    else:
                        warnings.append(
                            f"第 {page_number} 页有图片资源，但 Markdown 中未找到对应引用：{original_ref}"
                        )
                    saved_image_count += 1
                except Exception as exc:  # 单张图片失败不能导致整份文档失败
                    warnings.append(
                        f"第 {page_number} 页图片下载失败（{Path(original_ref).name}）：{exc}"
                    )
                    if original_ref in page_text:
                        page_text = page_text.replace(original_ref, resource_url)
                finally:
                    if download_dir is not None:
                        shutil.rmtree(download_dir, ignore_errors=True)

        if page_text.strip():
            markdown_parts.append(page_text.strip())

    markdown_content = "\n\n".join(markdown_parts).strip()
    if not markdown_content:
        raise ValueError("API 已返回页面，但没有提取到 Markdown 正文。")

    _atomic_write_text(markdown_path, markdown_content + "\n", overwrite)
    return ConversionOutcome(
        markdown_path=markdown_path,
        page_count=len(pages),
        image_count=saved_image_count,
        warnings=tuple(warnings),
    )
