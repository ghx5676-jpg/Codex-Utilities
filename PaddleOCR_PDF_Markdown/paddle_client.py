"""PaddleOCR 官方在线 API SDK 适配层。"""

from __future__ import annotations

from pathlib import Path
from typing import Any
from config import VL_MODELS


def create_client(
    token: str, request_timeout: float = 300.0, poll_timeout: float = 1800.0
) -> Any:
    """延迟导入官方 SDK 并创建客户端。"""
    if not token or not token.strip():
        raise ValueError("请先填写 PaddleOCR Access Token。")
    try:
        from paddleocr import PaddleOCRClient
    except ImportError as exc:
        raise RuntimeError(
            "未检测到 PaddleOCR SDK。请先在项目目录运行 install.bat，完成安装后再启动软件。"
        ) from exc

    return PaddleOCRClient(
        token=token.strip(),
        request_timeout=request_timeout,
        poll_timeout=poll_timeout,
    )


def build_options(
    model: str,
    prettify_markdown: bool,
    use_chart_recognition: bool,
    download_images: bool,
) -> Any:
    """根据所选文档模型创建相匹配的官方 Options 对象。"""
    try:
        from paddleocr import PaddleOCRVLOptions, PPStructureV3Options
    except ImportError as exc:
        raise RuntimeError(
            "当前 PaddleOCR 安装缺少官方 API Options 类型，请升级到项目要求的版本。"
        ) from exc

    if model in VL_MODELS:
        return PaddleOCRVLOptions(
            use_doc_orientation_classify=True,
            use_doc_unwarping=True,
            use_layout_detection=True,
            use_chart_recognition=use_chart_recognition,
            prettify_markdown=prettify_markdown,
            return_markdown_images=download_images,
        )
    if model == "PP-StructureV3":
        return PPStructureV3Options(
            use_doc_orientation_classify=True,
            use_doc_unwarping=True,
            use_chart_recognition=use_chart_recognition,
            use_table_recognition=True,
            use_formula_recognition=True,
            prettify_markdown=prettify_markdown,
            return_markdown_images=download_images,
        )
    raise ValueError(f"不支持的文档解析模型：{model}")


def parse_pdf(
    client: Any,
    pdf_path: Path,
    model: str,
    prettify_markdown: bool,
    use_chart_recognition: bool,
    download_images: bool,
) -> Any:
    """调用 SDK 的 parse_document，等待云端文档解析任务完成。"""
    options = build_options(
        model=model,
        prettify_markdown=prettify_markdown,
        use_chart_recognition=use_chart_recognition,
        download_images=download_images,
    )
    args = dict(model=model, file_path=str(pdf_path.resolve()), options=options)
    if not hasattr(client, "submit_document_parsing"):
        return client.parse_document(**args)
    if model == "PaddleOCR-VL-1.8":
        # SDK 3.7.0 lacks VL-1.8 in its enum. The v2 transport accepts
        # the official model ID directly and the poller accepts a job ID.
        job = client._http.submit_file(model, args["file_path"], options.to_payload())
    else:
        job = client.submit_document_parsing(**args)
    try:
        return client.wait_document_parsing_result(job)
    except Exception as error:
        # A brief interruption while waiting does not require uploading again.
        if type(error).__name__ not in (
            "RequestTimeoutError",
            "NetworkError",
            "PollTimeoutError",
            "ServiceUnavailableError",
        ):
            raise
        import time

        time.sleep(4)
        return client.wait_document_parsing_result(job)
