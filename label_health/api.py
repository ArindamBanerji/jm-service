"""Anonymous Label Health Report routes."""
from __future__ import annotations
import asyncio
from contextlib import redirect_stdout
from io import BytesIO, StringIO
from pathlib import Path
import subprocess
import sys
import csv
import json
import secrets
from typing import Any, MutableMapping, cast
import pandas as pd
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, Response
from starlette.datastructures import UploadFile
from python_multipart.exceptions import MultipartParseError
from starlette.formparsers import MultiPartException, MultiPartParser
from label_health.ingest import _RESERVED, factor_columns, infer_config, normalize_csv, validate_csv
from label_health.analyze import run_analysis
from label_health.render import render_html_report, render_pdf
from safety.preprocessor import AnnotatorAliases, parse_annotation_json, preprocess
from dakshineshwari_common.pii_validator import validate_no_pii

router = APIRouter(prefix="/v1/label-health", tags=["Label Health Report"])
_MAX_BYTES = 10 * 1024 * 1024
_MAX_REQUEST_BYTES = _MAX_BYTES + 64 * 1024
_UPLOAD_TIMEOUT = 30
_MAX_ROWS = 10_000
_MAX_FACTORS = 64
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
            # Bound the column union before pandas densifies sparse annotation rows.
            dynamic_columns: set[str] = set()
            for annotation in records:
                for name in annotation:
                    if name not in _RESERVED:
                        dynamic_columns.add(name)
                        if len(dynamic_columns) > _MAX_FACTORS:
                            raise HTTPException(413, "Annotation input exceeds 64 factor columns")
            raw_df = pd.DataFrame.from_records(records)
            header = list(raw_df.columns)
            df = normalize_csv(raw_df)
        else:
            reader = csv.reader(StringIO(source, newline=""), strict=True)
            header = next(reader)
            if len(header) > _MAX_FACTORS + len(_RESERVED) or sum(name not in _RESERVED for name in header) > _MAX_FACTORS:
                raise HTTPException(413, "CSV exceeds 64 factor columns")
            if len(set(header)) != len(header) or any(not name.strip() for name in header):
                raise ValueError("CSV headers must be unique and nonempty")
            count = 0
            for row in reader:
                if not row:
                    continue
                count += 1
                if count > _MAX_ROWS:
                    raise HTTPException(413, "CSV exceeds 10,000 rows")
                if len(row) > len(header):
                    raise ValueError("CSV row exceeds header width")
            df = normalize_csv(pd.read_csv(BytesIO(data), encoding="utf-8-sig", on_bad_lines="error"))
        if any(not name.strip() for name in header):
            raise ValueError("Annotation fields must be nonempty")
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


async def _run_report(data: bytes, output: str, file_format: str) -> Any:
    # A native renderer cannot be interrupted by cancelling its Python thread.
    # Terminate and reap the child before releasing the report's admission slot.
    worker = subprocess.Popen(
        [sys.executable, "-m", "label_health.api", output, file_format],
        cwd=Path(__file__).resolve().parents[1], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    transfer = asyncio.get_running_loop().run_in_executor(None, worker.communicate, data)
    try:
        payload, _ = await asyncio.shield(transfer)
    finally:
        if worker.poll() is None:
            worker.kill()
        await asyncio.shield(transfer)
    if worker.returncode == 2:
        error = json.loads(payload)
        raise HTTPException(error["status"], detail=error["detail"])
    if worker.returncode:
        raise RuntimeError("Report worker failed")
    if output == "pdf":
        return payload
    return json.loads(payload) if output == "json" else payload.decode("utf-8")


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
        file_format = "json" if file.filename.lower().endswith(".json") else "csv"
        try:
            return await asyncio.wait_for(_run_report(data, output, file_format), timeout=_TIMEOUT)
        except TimeoutError as exc:
            raise HTTPException(status_code=504, detail="Report generation timed out") from exc
    finally:
        _slots.release()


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
            content_type = bounded_request.headers.get("content-type", "").split(";", 1)[0].strip().lower()
            if content_type != "multipart/form-data":
                raise HTTPException(400, "Expected multipart/form-data")
            parser = _MemoryMultipartParser(bounded_request.headers, bounded_request.stream(),
                                            max_files=1, max_fields=0, max_part_size=_MAX_REQUEST_BYTES)
            form = await asyncio.wait_for(parser.parse(), timeout=max(0, deadline - asyncio.get_running_loop().time()))
        except TimeoutError as exc:
            raise HTTPException(status_code=408, detail="Upload timed out") from exc
        except (MultiPartException, MultipartParseError) as exc:
            raise HTTPException(400, "Malformed multipart upload") from exc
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

if __name__ == "__main__":
    output, file_format = sys.argv[1:]
    try:
        # Renderers can print installation diagnostics. Only response bytes
        # belong on the worker protocol stream.
        with redirect_stdout(sys.stderr):
            result = _run_sync(sys.stdin.buffer.read(), output, file_format)
    except (HTTPException, ValueError) as error:
        status = error.status_code if isinstance(error, HTTPException) else 422
        detail = error.detail if isinstance(error, HTTPException) else error.args[0]
        if status == 422 and isinstance(detail, str):
            detail = [detail]
        sys.stdout.buffer.write(json.dumps({"status": status, "detail": detail}).encode())
        sys.exit(2)
    if output == "json":
        result = json.dumps(result)
    sys.stdout.buffer.write(result if isinstance(result, bytes) else result.encode("utf-8"))
