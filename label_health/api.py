"""Anonymous Label Health Report routes."""
from __future__ import annotations
import asyncio
from concurrent.futures import ThreadPoolExecutor
from io import BytesIO
import csv
import json
import secrets
from typing import Any, MutableMapping, cast
import pandas as pd
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, Response
from starlette.datastructures import UploadFile
from starlette.formparsers import MultiPartParser
from label_health.ingest import factor_columns, infer_config, normalize_csv, validate_csv
from label_health.analyze import run_analysis
from label_health.render import render_html_report, render_pdf
from safety.preprocessor import AnnotatorAliases, parse_annotation_json, preprocess
from dakshineshwari_common.pii_validator import validate_no_pii

router = APIRouter(prefix="/v1/label-health", tags=["Label Health Report"])
_MAX_BYTES = 10 * 1024 * 1024
_MAX_REQUEST_BYTES = _MAX_BYTES + 64 * 1024
_UPLOAD_TIMEOUT = 30
_executor = ThreadPoolExecutor(max_workers=2)
_slots = asyncio.Semaphore(2)
_ADMISSION_WAIT = 0.01
_waiters = 0
_TIMEOUT = 60
_NAMED_FACTORS = frozenset({"model_confidence", "item_difficulty", "annotator_agreement",
                            "quality", "difficulty"})


class _MemoryMultipartParser(MultiPartParser):
    spool_max_size = _MAX_REQUEST_BYTES + 1


def _run_sync(data: bytes, output: str, file_format: str = "csv") -> Any:
    if not data or b"\x00" in data:
        raise ValueError("CSV is empty or contains invalid bytes")
    try:
        source = data.decode("utf-8-sig")
        if file_format == "json":
            records = parse_annotation_json(json.loads(source))
            raw_df = pd.DataFrame.from_records(records)
            header = list(raw_df.columns)
            df = normalize_csv(raw_df)
        else:
            header = next(csv.reader(source.splitlines(), strict=True))
            df = normalize_csv(pd.read_csv(BytesIO(data), encoding="utf-8-sig", on_bad_lines="error"))
        if len(set(header)) != len(header) or any(not name.strip() for name in header):
            raise ValueError("CSV headers must be unique and nonempty")
        if validate_no_pii({"header": header}):
            raise ValueError("CSV header contains sensitive data")
    except (UnicodeError, csv.Error, StopIteration, json.JSONDecodeError, RecursionError,
            pd.errors.ParserError, pd.errors.EmptyDataError, ValueError) as exc:
        raise ValueError("Invalid annotation input") from None
    aliases = AnnotatorAliases(secrets.token_hex(32))
    declared_factors = {name for name in header if name.startswith("factor_")} | _NAMED_FACTORS
    if {"proposed_action", "actual_action", "verified"} <= set(header):
        declared_factors |= {name[7:] for name in header if name.startswith("factor_")}
    factors = [name for name in factor_columns(df) if name in declared_factors]
    safe = []
    for record in df.to_dict(orient="records"):
        record = {key: (value if isinstance(value, (dict, list)) else
                        None if pd.isna(value) else value) for key, value in record.items()}
        values = cast(dict[str, Any], record)
        clean = preprocess({**values, "factors": {name: values[name] for name in factors}}, aliases)
        clean.update(clean.pop("factors"))
        safe.append(clean)
    df = pd.DataFrame.from_records(safe)
    checked = validate_csv(df)
    if not checked.is_valid:
        raise ValueError(checked.errors)
    config = infer_config(df)
    report = run_analysis(df, config)
    report["warnings"].extend(checked.warnings)
    if output == "json":
        return report
    html = render_html_report(report)
    return render_pdf(html) if output == "pdf" else html


async def _analyze(file: UploadFile, output: str, *, slot_acquired: bool = False,
                   intake_deadline: float | None = None) -> Any:
    global _waiters
    if not slot_acquired:
        if _slots.locked() or _waiters >= 2:
            raise HTTPException(status_code=503, detail="Report workers are busy")
        _waiters += 1
        try:
            await asyncio.wait_for(_slots.acquire(), timeout=_ADMISSION_WAIT)
        except TimeoutError:
            raise HTTPException(status_code=503, detail="Report workers are busy") from None
        finally:
            _waiters -= 1
    try:
        if not file.filename or not file.filename.lower().endswith((".csv", ".json")):
            raise HTTPException(status_code=422, detail=["Upload a CSV or JSON file"])
        if validate_no_pii({"filename": file.filename}):
            raise HTTPException(status_code=422, detail=["Upload filename contains sensitive data"])
        if intake_deadline is None:
            data = await file.read(_MAX_BYTES + 1)
        else:
            remaining = intake_deadline - asyncio.get_running_loop().time()
            if remaining <= 0:
                raise HTTPException(status_code=408, detail="Upload timed out")
            try:
                data = await asyncio.wait_for(file.read(_MAX_BYTES + 1), timeout=remaining)
            except TimeoutError as exc:
                raise HTTPException(status_code=408, detail="Upload timed out") from exc
        if len(data) > _MAX_BYTES:
            raise HTTPException(status_code=413, detail="CSV exceeds 10 MiB")
        loop = asyncio.get_running_loop()
        file_format = "json" if file.filename.lower().endswith(".json") else "csv"
        future = (loop.run_in_executor(_executor, _run_sync, data, output, file_format)
                  if file_format == "json" else loop.run_in_executor(_executor, _run_sync, data, output))
    except BaseException:
        _slots.release()
        raise
    future.add_done_callback(lambda _: _slots.release())
    try:
        return await asyncio.wait_for(asyncio.shield(future), timeout=_TIMEOUT)
    except TimeoutError as exc:
        raise HTTPException(status_code=504, detail="Report generation timed out") from exc
    except ValueError as exc:
        detail = exc.args[0] if isinstance(exc.args[0], list) else [str(exc)]
        raise HTTPException(status_code=422, detail=detail) from exc


async def _analyze_request(request: Request, output: str) -> Any:
    """Reserve a worker slot before Starlette parses the multipart body."""
    global _waiters
    content_length = request.headers.get("content-length")
    if content_length is not None:
        try:
            if not content_length.isascii() or not content_length.isdecimal():
                raise ValueError("Invalid Content-Length")
            if int(content_length) > _MAX_REQUEST_BYTES:
                raise HTTPException(status_code=413, detail="Upload exceeds 10 MiB")
        except ValueError as exc:
            raise HTTPException(status_code=400, detail="Invalid Content-Length") from exc
    if _slots.locked() or _waiters >= 2:
        raise HTTPException(status_code=503, detail="Report workers are busy")
    _waiters += 1
    try:
        await asyncio.wait_for(_slots.acquire(), timeout=_ADMISSION_WAIT)
    except TimeoutError:
        raise HTTPException(status_code=503, detail="Report workers are busy") from None
    finally:
        _waiters -= 1
    deadline = asyncio.get_running_loop().time() + _UPLOAD_TIMEOUT
    received = 0

    async def limited_receive() -> MutableMapping[str, Any]:
        nonlocal received
        message = await request.receive()
        if message["type"] == "http.request":
            received += len(message.get("body", b""))
            if received > _MAX_REQUEST_BYTES:
                raise HTTPException(status_code=413, detail="Upload exceeds 10 MiB")
        return message

    bounded_request: Request = Request(request.scope, receive=limited_receive)
    try:
        try:
            parser = _MemoryMultipartParser(bounded_request.headers, bounded_request.stream(),
                                            max_files=1, max_fields=0, max_part_size=_MAX_REQUEST_BYTES)
            form = await asyncio.wait_for(parser.parse(), timeout=max(0, deadline - asyncio.get_running_loop().time()))
        except TimeoutError as exc:
            raise HTTPException(status_code=408, detail="Upload timed out") from exc
        file = form.get("file")
        if not isinstance(file, UploadFile):
            await form.close()
            raise HTTPException(status_code=422, detail=["Upload a CSV file"])
    except BaseException:
        _slots.release()
        raise
    try:
        return await _analyze(file, output, slot_acquired=True, intake_deadline=deadline)
    finally:
        await form.close()


@router.post("/analyze")
async def analyze(request: Request) -> JSONResponse:
    return JSONResponse(await _analyze_request(request, "json"))


@router.post("/report", response_class=HTMLResponse)
async def report_html(request: Request) -> HTMLResponse:
    return HTMLResponse(await _analyze_request(request, "html"))


@router.post("/report/pdf", response_class=Response, responses={200: {"content": {"application/pdf": {}}}})
async def report_pdf(request: Request) -> Response:
    return Response(await _analyze_request(request, "pdf"), media_type="application/pdf",
                    headers={"Content-Disposition": 'attachment; filename="label_health_report.pdf"'})
