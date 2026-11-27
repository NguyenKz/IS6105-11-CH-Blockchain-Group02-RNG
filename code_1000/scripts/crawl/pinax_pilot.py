#!/usr/bin/env python3
"""Read-only BSC mainnet pilot crawler for the Direction 1 study.

The script deliberately uses only Python's standard library. It keeps raw
responses, bounds retries, and never sends a transaction.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import quote
from urllib.request import Request, urlopen


CHAIN_ID = 56
DEFAULT_RPC_BASE_URL = "https://bsc.rpc.pinax.network"
PUBLIC_RPC_URL = "https://bsc-dataseed.bnbchain.org"
MAX_ATTEMPTS = 3
RPC_TIMEOUT_SECONDS = 30
MAX_RESPONSE_BYTES = 50_000_000

READ_ONLY_METHODS = frozenset(
    {
        "eth_chainId",
        "eth_getBlockByNumber",
        "eth_getBlockByHash",
        "eth_getBlockReceipts",
        "eth_getTransactionReceipt",
        "eth_getCode",
        "eth_call",
        "debug_traceTransaction",
        "trace_transaction",
    }
)


class CrawlError(Exception):
    """Expected, reportable crawler failure."""


class CallBudgetExceeded(CrawlError):
    pass


class CallBudget:
    def __init__(self, limit: int | None) -> None:
        self.limit = limit
        self.used = 0

    def take(self) -> None:
        if self.limit is not None and self.used >= self.limit:
            raise CallBudgetExceeded(f"request budget exhausted at {self.used} calls")
        self.used += 1


class RpcError(CrawlError):
    def __init__(self, method: str, reason: str):
        self.method = method
        self.reason = reason
        super().__init__(f"{method}: {reason}")


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def compact_json(value: Any) -> bytes:
    return json.dumps(
        value, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    ).encode("utf-8")


def sha256_bytes(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def sha256_json(value: Any) -> str:
    return sha256_bytes(compact_json(value))


def load_dotenv(path: Path) -> dict[str, str]:
    """Read simple KEY=VALUE lines without executing the file as shell code."""

    if not path.exists():
        return {}

    values: dict[str, str] = {}
    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[7:].lstrip()
        name, separator, value = line.partition("=")
        if not separator or not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", name.strip()):
            continue
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in {"'", '"'}:
            value = value[1:-1]
        values[name.strip()] = value
    return values


def config_value(name: str, dotenv: dict[str, str], default: str | None = None) -> str | None:
    value = os.environ.get(name)
    if value:
        return value
    return dotenv.get(name, default)


class RpcClient:
    """Small JSON-RPC client with an absolute request budget."""

    def __init__(
        self,
        endpoint: str,
        source_rpc_id: str,
        budget: CallBudget,
    ) -> None:
        self.endpoint = endpoint
        self.source_rpc_id = source_rpc_id
        self.budget = budget
        self.request_count = 0
        self.retry_count = 0

    def call(self, method: str, params: list[Any]) -> Any:
        if method not in READ_ONLY_METHODS:
            raise RpcError(method, "method is outside the read-only allowlist")

        payload = json.dumps(
            {"jsonrpc": "2.0", "method": method, "params": params, "id": 1}
        ).encode("utf-8")
        last_reason = "request failed"

        for attempt in range(MAX_ATTEMPTS):
            self.budget.take()
            self.request_count += 1
            request = Request(
                self.endpoint,
                data=payload,
                headers={
                    "Content-Type": "application/json",
                    "Accept": "application/json",
                    "User-Agent": "direction-1-pinax-pilot/1.0",
                },
                method="POST",
            )
            try:
                with urlopen(request, timeout=RPC_TIMEOUT_SECONDS) as response:
                    raw = response.read(MAX_RESPONSE_BYTES + 1)
                    if len(raw) > MAX_RESPONSE_BYTES:
                        raise RpcError(method, "response exceeded the size limit")
                    data = json.loads(raw.decode("utf-8"))
                if not isinstance(data, dict):
                    raise RpcError(method, "response was not a JSON object")
                if "error" in data:
                    error = data.get("error") or {}
                    code = error.get("code", "unknown") if isinstance(error, dict) else "unknown"
                    message = error.get("message", "RPC error") if isinstance(error, dict) else "RPC error"
                    last_reason = f"RPC error {code}: {message}"
                    if not self._retryable_message(str(message)) or attempt == MAX_ATTEMPTS - 1:
                        raise RpcError(method, last_reason)
                elif "result" in data:
                    return data["result"]
                else:
                    raise RpcError(method, "response had neither result nor error")
            except HTTPError as error:
                last_reason = f"HTTP {error.code}"
                if error.code not in {429, 500, 502, 503, 504} or attempt == MAX_ATTEMPTS - 1:
                    raise RpcError(method, last_reason) from error
            except (URLError, TimeoutError, OSError, json.JSONDecodeError) as error:
                last_reason = type(error).__name__
                if attempt == MAX_ATTEMPTS - 1:
                    raise RpcError(method, last_reason) from error

            self.retry_count += 1
            time.sleep(2**attempt)

        raise RpcError(method, last_reason)

    @staticmethod
    def _retryable_message(message: str) -> bool:
        lowered = message.lower()
        return any(word in lowered for word in ("rate", "limit", "timeout", "temporar"))


def pinax_endpoint(base_url: str, api_key: str) -> str:
    return f"{base_url.rstrip('/')}/v1/{quote(api_key, safe='')}/"


def hex_int(value: Any) -> int:
    if not isinstance(value, str) or not value.startswith("0x"):
        raise CrawlError(f"expected a hexadecimal quantity, got {type(value).__name__}")
    return int(value, 16)


def block_tag(number: int) -> str:
    return hex(number)


def block_number(block: dict[str, Any]) -> int:
    return hex_int(block.get("number"))


def write_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )


def raw_envelope(
    *,
    method: str,
    source_rpc_id: str,
    requested_block: int | None,
    response: Any,
    status: str,
    failure_reason: str | None = None,
    block_hash: str | None = None,
    parent_hash: str | None = None,
) -> dict[str, Any]:
    return {
        "metadata": {
            "request_method": method,
            "block_number": requested_block,
            "block_hash": block_hash,
            "parent_hash": parent_hash,
            "source_rpc_id": source_rpc_id,
            "retrieved_at_utc": utc_now(),
            "response_sha256": sha256_json(response),
            "crawl_status": status,
            "failure_reason": failure_reason,
        },
        "response": response,
    }


def save_raw(
    path: Path,
    *,
    method: str,
    source_rpc_id: str,
    requested_block: int | None,
    response: Any,
    status: str,
    failure_reason: str | None = None,
    block_hash: str | None = None,
    parent_hash: str | None = None,
) -> None:
    write_json(
        path,
        raw_envelope(
            method=method,
            source_rpc_id=source_rpc_id,
            requested_block=requested_block,
            response=response,
            status=status,
            failure_reason=failure_reason,
            block_hash=block_hash,
            parent_hash=parent_hash,
        ),
    )


def error_text(error: Exception) -> str:
    if isinstance(error, RpcError):
        return error.reason
    return str(error)


def get_block(client: RpcClient, number: int, raw_dir: Path | None) -> dict[str, Any] | None:
    try:
        block = client.call("eth_getBlockByNumber", [block_tag(number), True])
        if not isinstance(block, dict):
            raise CrawlError("block response was empty")
        if raw_dir is not None:
            save_raw(
                raw_dir / f"block_{number:08d}.json",
                method="eth_getBlockByNumber",
                source_rpc_id=client.source_rpc_id,
                requested_block=number,
                response=block,
                status="SUCCESS",
                block_hash=block.get("hash"),
                parent_hash=block.get("parentHash"),
            )
        return block
    except Exception as error:
        if raw_dir is not None:
            save_raw(
                raw_dir / f"block_{number:08d}.json",
                method="eth_getBlockByNumber",
                source_rpc_id=client.source_rpc_id,
                requested_block=number,
                response=None,
                status="FAILED",
                failure_reason=error_text(error),
            )
        return None


def receipt_data(
    client: RpcClient,
    block: dict[str, Any],
    raw_dir: Path | None,
) -> tuple[list[dict[str, Any]], str, list[str]]:
    number = block_number(block)
    block_hash = block.get("hash")
    parent_hash = block.get("parentHash")
    transactions = block.get("transactions") or []

    try:
        receipts = client.call("eth_getBlockReceipts", [block_hash])
        if not isinstance(receipts, list):
            raise CrawlError("block receipts response was not a list")
        if raw_dir is not None:
            save_raw(
                raw_dir / f"receipts_{number:08d}.json",
                method="eth_getBlockReceipts",
                source_rpc_id=client.source_rpc_id,
                requested_block=number,
                response=receipts,
                status="SUCCESS",
                block_hash=block_hash,
                parent_hash=parent_hash,
            )
        return [item for item in receipts if isinstance(item, dict)], "BLOCK", []
    except Exception as batch_error:
        fallback_items: list[dict[str, Any]] = []
        failures: list[str] = [f"eth_getBlockReceipts: {error_text(batch_error)}"]
        for transaction in transactions:
            tx_hash = transaction.get("hash") if isinstance(transaction, dict) else None
            if not tx_hash:
                failures.append("transaction without hash")
                continue
            try:
                receipt = client.call("eth_getTransactionReceipt", [tx_hash])
                fallback_items.append({"transaction_hash": tx_hash, "response": receipt})
            except Exception as error:
                failures.append(f"{tx_hash}: {error_text(error)}")
                fallback_items.append(
                    {"transaction_hash": tx_hash, "response": None, "failure_reason": error_text(error)}
                )
        if raw_dir is not None:
            save_raw(
                raw_dir / f"receipts_{number:08d}.json",
                method="eth_getTransactionReceipt",
                source_rpc_id=client.source_rpc_id,
                requested_block=number,
                response={
                    "fallback_from": "eth_getBlockReceipts",
                    "responses": fallback_items,
                },
                status="FALLBACK",
                failure_reason="; ".join(failures),
                block_hash=block_hash,
                parent_hash=parent_hash,
            )
        receipts = [
            item["response"]
            for item in fallback_items
            if isinstance(item.get("response"), dict)
        ]
        return receipts, "TRANSACTION", failures


def candidate_transactions(blocks: list[dict[str, Any]]) -> list[tuple[dict[str, Any], dict[str, Any]]]:
    candidates: list[tuple[dict[str, Any], dict[str, Any]]] = []
    for block in blocks:
        for transaction in block.get("transactions") or []:
            if not isinstance(transaction, dict):
                continue
            if not transaction.get("to") or transaction.get("input") in {None, "0x"}:
                continue
            candidates.append((block, transaction))
    return candidates


def probe_candidate(
    client: RpcClient,
    candidates: list[tuple[dict[str, Any], dict[str, Any]]],
    raw_dir: Path | None,
) -> dict[str, Any] | None:
    for block, transaction in candidates[:8]:
        number = block_number(block)
        previous_number = number - 1
        tx_hash = transaction.get("hash")
        address = transaction.get("to")
        try:
            code = client.call("eth_getCode", [address, block_tag(previous_number)])
            if not isinstance(code, str) or code in {"0x", "0x0"}:
                continue
            call_object: dict[str, Any] = {
                "to": address,
                "data": transaction.get("input", "0x"),
            }
            if transaction.get("from"):
                call_object["from"] = transaction["from"]
            if transaction.get("value"):
                call_object["value"] = transaction["value"]
            call_result = client.call("eth_call", [call_object, block_tag(previous_number)])
            if raw_dir is not None:
                save_raw(
                    raw_dir / f"code_{tx_hash}.json",
                    method="eth_getCode",
                    source_rpc_id=client.source_rpc_id,
                    requested_block=previous_number,
                    response=code,
                    status="SUCCESS",
                    block_hash=block.get("hash"),
                    parent_hash=block.get("parentHash"),
                )
                save_raw(
                    raw_dir / f"call_{tx_hash}.json",
                    method="eth_call",
                    source_rpc_id=client.source_rpc_id,
                    requested_block=previous_number,
                    response=call_result,
                    status="SUCCESS",
                    block_hash=block.get("hash"),
                    parent_hash=block.get("parentHash"),
                )
            return {
                "block_number": number,
                "block_hash": block.get("hash"),
                "transaction_hash": tx_hash,
                "to": address,
                "state_block_number": previous_number,
                "code_bytes": max(0, (len(code) - 2) // 2),
                "eth_call_status": "SUCCESS",
            }
        except Exception:
            continue
    return None


def trace_transaction(
    client: RpcClient,
    tx_hash: str,
    raw_dir: Path | None,
    block_number_hint: int | None,
) -> dict[str, Any]:
    errors: list[str] = []
    for method, params in (
        ("debug_traceTransaction", [tx_hash, {}]),
        ("trace_transaction", [tx_hash]),
    ):
        try:
            result = client.call(method, params)
            if raw_dir is not None:
                save_raw(
                    raw_dir / f"trace_{tx_hash}.json",
                    method=method,
                    source_rpc_id=client.source_rpc_id,
                    requested_block=block_number_hint,
                    response=result,
                    status="SUCCESS",
                )
            return {"status": "SUCCESS", "method": method, "transaction_hash": tx_hash}
        except Exception as error:
            errors.append(f"{method}: {error_text(error)}")

    if raw_dir is not None:
        save_raw(
            raw_dir / f"trace_{tx_hash}.json",
            method="trace_transaction",
            source_rpc_id=client.source_rpc_id,
            requested_block=block_number_hint,
            response=None,
            status="FAILED",
            failure_reason="; ".join(errors),
        )
    return {
        "status": "FAILED",
        "method": None,
        "transaction_hash": tx_hash,
        "failure_reason": "; ".join(errors),
    }


def preflight(client: RpcClient, public_client: RpcClient) -> dict[str, Any]:
    result: dict[str, Any] = {
        "chain_id": None,
        "finalized_block": None,
        "full_transactions": False,
        "receipts": False,
        "historical_code": False,
        "historical_call": False,
        "trace": False,
        "public_cross_check": False,
        "failures": [],
    }
    try:
        result["chain_id"] = hex_int(client.call("eth_chainId", []))
        if result["chain_id"] != CHAIN_ID:
            raise CrawlError(f"unexpected chain id {result['chain_id']}")
    except Exception as error:
        result["failures"].append(f"chain_id: {error_text(error)}")
        return result

    try:
        marker = client.call("eth_getBlockByNumber", ["finalized", False])
        if not isinstance(marker, dict) or not marker.get("number"):
            raise CrawlError("finalized block response was empty")
        finalized_number = block_number(marker)
        result["finalized_block"] = {
            "number": finalized_number,
            "hash": marker.get("hash"),
            "parent_hash": marker.get("parentHash"),
        }
        full_block = client.call("eth_getBlockByNumber", [block_tag(finalized_number), True])
        if not isinstance(full_block, dict) or not isinstance(full_block.get("transactions"), list):
            raise CrawlError("full transaction block response was incomplete")
        result["full_transactions"] = True
    except Exception as error:
        result["failures"].append(f"finalized/full block: {error_text(error)}")
        return result

    try:
        receipts = client.call("eth_getBlockReceipts", [result["finalized_block"]["hash"]])
        result["receipts"] = isinstance(receipts, list)
    except Exception as error:
        transactions = full_block.get("transactions") or []
        if transactions:
            try:
                result["receipts"] = isinstance(
                    client.call("eth_getTransactionReceipt", [transactions[0].get("hash")]), dict
                )
                result["receipt_fallback"] = True
            except Exception as fallback_error:
                result["failures"].append(f"receipts: {error_text(fallback_error)}")
        else:
            result["failures"].append(f"receipts: {error_text(error)}")

    candidates = candidate_transactions([full_block])
    candidate = probe_candidate(client, candidates, None)
    if candidate:
        result["historical_code"] = True
        result["historical_call"] = True
        result["candidate"] = candidate
        trace = trace_transaction(client, candidate["transaction_hash"], None, candidate["block_number"])
        result["trace"] = trace["status"] == "SUCCESS"
        result["trace_method"] = trace.get("method")
        if trace["status"] != "SUCCESS":
            result["failures"].append(f"trace: {trace.get('failure_reason', 'unavailable')}")
    else:
        result["failures"].append("historical code/call: no suitable contract transaction")

    try:
        number = result["finalized_block"]["number"]
        public_block = public_client.call("eth_getBlockByNumber", [block_tag(number), False])
        result["public_cross_check"] = (
            isinstance(public_block, dict)
            and public_block.get("hash") == result["finalized_block"]["hash"]
            and public_block.get("parentHash") == result["finalized_block"]["parent_hash"]
        )
        if not result["public_cross_check"]:
            result["failures"].append("public RPC hash/parent mismatch")
    except Exception as error:
        result["failures"].append(f"public RPC cross-check: {error_text(error)}")

    critical = (
        result["chain_id"] == CHAIN_ID
        and result["finalized_block"] is not None
        and result["full_transactions"]
        and result["receipts"]
        and result["historical_code"]
        and result["historical_call"]
        and result["trace"]
        and result["public_cross_check"]
    )
    result["gate_pass"] = critical
    return result


def integrity_report(
    blocks: list[dict[str, Any]],
    receipts_by_block: dict[int, tuple[list[dict[str, Any]], str, list[str]]],
) -> dict[str, Any]:
    continuity_failures: list[str] = []
    index_failures: list[str] = []
    receipt_summary: dict[str, Any] = {}
    seen_hashes: set[str] = set()

    for previous, current in zip(blocks, blocks[1:]):
        if current.get("parentHash") != previous.get("hash"):
            continuity_failures.append(
                f"{block_number(current)} parentHash does not match {block_number(previous)} hash"
            )

    for block in blocks:
        number = block_number(block)
        indexes: set[int] = set()
        transaction_hashes: set[str] = set()
        for expected_index, transaction in enumerate(block.get("transactions") or []):
            tx_hash = transaction.get("hash")
            index = hex_int(transaction.get("transactionIndex")) if transaction.get("transactionIndex") else None
            if index is None or index != expected_index or index in indexes:
                index_failures.append(f"block {number} transaction index {expected_index}")
            if index is not None:
                indexes.add(index)
            if tx_hash:
                if tx_hash in seen_hashes:
                    index_failures.append(f"duplicate transaction hash {tx_hash}")
                seen_hashes.add(tx_hash)
                transaction_hashes.add(tx_hash)

        receipts, mode, failures = receipts_by_block.get(number, ([], "NONE", ["missing receipt result"]))
        receipt_hashes = {item.get("transactionHash") for item in receipts if item.get("transactionHash")}
        missing = sorted(transaction_hashes - receipt_hashes)
        receipt_summary[str(number)] = {
            "mode": mode,
            "transactions": len(transaction_hashes),
            "receipts": len(receipt_hashes),
            "coverage": (len(transaction_hashes) - len(missing)) / len(transaction_hashes)
            if transaction_hashes
            else 1.0,
            "missing_transaction_hashes": missing,
            "failures": failures,
        }

    return {
        "parent_hash_continuity": not continuity_failures,
        "continuity_failures": continuity_failures,
        "transaction_indexes_valid": not index_failures,
        "transaction_index_failures": index_failures,
        "receipt_summary": receipt_summary,
    }


def write_normalized(
    path: Path,
    blocks: list[dict[str, Any]],
    receipts_by_block: dict[int, tuple[list[dict[str, Any]], str, list[str]]],
    integrity: dict[str, Any],
) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as handle:
        for block in blocks:
            number = block_number(block)
            receipts, mode, failures = receipts_by_block.get(number, ([], "NONE", []))
            row = {
                "evidence_label": "OBSERVED",
                "source_rpc_id": "pinax-bsc-rpc",
                "block_number": number,
                "block_hash": block.get("hash"),
                "parent_hash": block.get("parentHash"),
                "timestamp": hex_int(block.get("timestamp")) if block.get("timestamp") else None,
                "transaction_count": len(block.get("transactions") or []),
                "transaction_hashes": [
                    tx.get("hash") for tx in block.get("transactions") or [] if tx.get("hash")
                ],
                "receipt_mode": mode,
                "receipt_count": len(receipts),
                "receipt_failures": failures,
                "parent_hash_continuity": integrity["parent_hash_continuity"],
            }
            handle.write(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n")


def file_records(root: Path) -> list[dict[str, Any]]:
    records: list[dict[str, Any]] = []
    for path in sorted(item for item in root.rglob("*") if item.is_file()):
        if path.name == "manifest.json":
            continue
        records.append(
            {
                "path": str(path.relative_to(root)),
                "bytes": path.stat().st_size,
                "sha256": sha256_bytes(path.read_bytes()),
            }
        )
    return records


def report_markdown(
    preflight_result: dict[str, Any],
    *,
    crawl_result: dict[str, Any] | None = None,
    call_counts: dict[str, int] | None = None,
) -> str:
    lines = [
        "# Pinax BSC preflight and pilot report",
        "",
        f"Generated: `{utc_now()}`",
        "",
        "This report covers read-only BSC mainnet requests. It does not prove historical builder behavior or attack success.",
        "",
        "## Preflight",
        "",
        f"- Gate: **{'PASS' if preflight_result.get('gate_pass') else 'FAIL'}**",
        f"- Chain ID: `{preflight_result.get('chain_id')}`",
        f"- Finalized block: `{(preflight_result.get('finalized_block') or {}).get('number')}`",
        f"- Full transactions: `{preflight_result.get('full_transactions')}`",
        f"- Receipts: `{preflight_result.get('receipts')}`",
        f"- Historical code: `{preflight_result.get('historical_code')}`",
        f"- Historical call: `{preflight_result.get('historical_call')}`",
        f"- Trace: `{preflight_result.get('trace')}` ({preflight_result.get('trace_method') or 'unavailable'})",
        f"- Public RPC hash check: `{preflight_result.get('public_cross_check')}`",
        "",
    ]
    if preflight_result.get("failures"):
        lines.extend(["Failures:", ""])
        lines.extend(f"- {failure}" for failure in preflight_result["failures"])
        lines.append("")
    if crawl_result is not None:
        lines.extend(
            [
                "## Pilot crawl",
                "",
                f"- Status: **{crawl_result.get('status')}**",
                f"- Requested blocks: `{crawl_result.get('requested_blocks')}`",
                f"- Retrieved blocks: `{crawl_result.get('retrieved_blocks')}`",
                f"- Receipt modes: `{crawl_result.get('receipt_modes')}`",
                f"- Parent continuity: `{crawl_result.get('integrity', {}).get('parent_hash_continuity')}`",
                f"- Transaction indexes valid: `{crawl_result.get('integrity', {}).get('transaction_indexes_valid')}`",
                "",
            ]
        )
        if crawl_result.get("failures"):
            lines.extend(["Failures:", ""])
            lines.extend(f"- {failure}" for failure in crawl_result["failures"])
            lines.append("")
    if call_counts:
        lines.extend(
            [
                "## Request accounting",
                "",
                f"- Pinax requests: `{call_counts.get('pinax')}`",
                f"- Public RPC requests: `{call_counts.get('public')}`",
                f"- Retries: `{call_counts.get('retries')}`",
                "- Retry policy: maximum three attempts per request, sequential backoff.",
                "- Rate-limit probing: not performed; the pilot does not intentionally generate load.",
                "",
            ]
        )
    lines.extend(
        [
            "## Interpretation boundary",
            "",
            "The pilot evaluates data-access feasibility only. It does not establish prevalence, exploitability rate, economic threshold, or that a historical builder attacked a transaction.",
            "",
        ]
    )
    return "\n".join(lines)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--blocks", type=int, default=20, help="number of consecutive finalized blocks")
    parser.add_argument("--output", default="data/pilot", help="pilot output directory")
    parser.add_argument("--trace-tx", help="trace one transaction hash")
    parser.add_argument("--preflight-only", action="store_true", help="run checks without creating raw data")
    parser.add_argument("--max-calls", type=int, help="absolute request limit across both RPC clients")
    args = parser.parse_args()
    if args.blocks < 1 or args.blocks > 1000:
        parser.error("--blocks must be between 1 and 1000")
    if args.max_calls is not None and args.max_calls < 1:
        parser.error("--max-calls must be positive")
    if args.trace_tx and not re.fullmatch(r"0x[a-fA-F0-9]{64}", args.trace_tx):
        parser.error("--trace-tx must be a 32-byte transaction hash")
    return args


def main() -> int:
    args = parse_args()
    direction_root = Path(__file__).resolve().parents[2]
    dotenv = load_dotenv(direction_root / ".env")
    api_key = config_value("PINAX_API_KEY", dotenv)
    if not api_key:
        print("PINAX_API_KEY is missing from the environment and final_project/main_direction/.env", file=sys.stderr)
        return 2

    base_url = config_value(
        "PINAX_RPC_BASE_URL",
        dotenv,
        config_value("PINAX_RPC_URL", dotenv, DEFAULT_RPC_BASE_URL),
    )
    assert base_url is not None
    budget = CallBudget(args.max_calls)
    pinax = RpcClient(pinax_endpoint(base_url, api_key), "pinax-bsc-rpc", budget)
    public = RpcClient(PUBLIC_RPC_URL, "bsc-public-rpc", budget)
    crawl_started = utc_now()

    preflight_result = preflight(pinax, public)
    report_path = Path("reports/pinax_preflight.md")

    if args.preflight_only:
        report_path.parent.mkdir(parents=True, exist_ok=True)
        report_path.write_text(
            report_markdown(
                preflight_result,
                call_counts={
                    "pinax": pinax.request_count,
                    "public": public.request_count,
                    "retries": pinax.retry_count + public.retry_count,
                },
            ),
            encoding="utf-8",
        )
        print(f"preflight={'PASS' if preflight_result.get('gate_pass') else 'FAIL'} report={report_path}")
        return 0 if preflight_result.get("gate_pass") else 2

    if not preflight_result.get("gate_pass"):
        report_path.parent.mkdir(parents=True, exist_ok=True)
        report_path.write_text(report_markdown(preflight_result), encoding="utf-8")
        print("preflight=FAIL crawl=NOT_STARTED report=reports/pinax_preflight.md")
        return 2

    output = Path(args.output)
    blocks_dir = output / "raw" / "blocks"
    receipts_dir = output / "raw" / "receipts"
    traces_dir = output / "raw" / "traces"
    state_dir = output / "raw" / "state"
    normalized_path = output / "normalized" / "block_contexts.jsonl"
    output.mkdir(parents=True, exist_ok=True)
    failures: list[str] = []

    finalized_number = preflight_result["finalized_block"]["number"]
    finalized_marker = preflight_result["finalized_block"]
    end_number = finalized_number - 1
    start_number = end_number - args.blocks + 1
    blocks: list[dict[str, Any]] = []
    receipts_by_block: dict[int, tuple[list[dict[str, Any]], str, list[str]]] = {}

    for number in range(start_number, end_number + 1):
        block = get_block(pinax, number, blocks_dir)
        if block is None:
            failures.append(f"block {number}: retrieval failed")
            continue
        blocks.append(block)
        receipts_by_block[number] = receipt_data(pinax, block, receipts_dir)

    blocks.sort(key=block_number)
    integrity = integrity_report(blocks, receipts_by_block)
    write_normalized(normalized_path, blocks, receipts_by_block, integrity)

    candidate = probe_candidate(pinax, candidate_transactions(blocks), state_dir)
    trace_target = args.trace_tx or (candidate or {}).get("transaction_hash")
    trace_result: dict[str, Any] | None = None
    trace_block_hint = (candidate or {}).get("block_number")
    if args.trace_tx:
        try:
            receipt = pinax.call("eth_getTransactionReceipt", [args.trace_tx])
            if isinstance(receipt, dict) and receipt.get("blockNumber"):
                trace_block_hint = hex_int(receipt["blockNumber"])
        except Exception as error:
            failures.append(f"trace transaction receipt: {error_text(error)}")
    if trace_target:
        trace_result = trace_transaction(pinax, trace_target, traces_dir, trace_block_hint)
        if trace_result["status"] != "SUCCESS":
            failures.append(f"trace: {trace_result.get('failure_reason', 'unavailable')}")
    else:
        failures.append("no candidate contract transaction available for trace")

    if len(blocks) != args.blocks:
        failures.append(f"retrieved {len(blocks)} of {args.blocks} requested blocks")
    if not integrity["parent_hash_continuity"]:
        failures.extend(integrity["continuity_failures"])
    if not integrity["transaction_indexes_valid"]:
        failures.extend(integrity["transaction_index_failures"])
    if candidate is None:
        failures.append("historical code/call probe did not succeed in the pilot sample")

    status = "PASS" if not failures else "PARTIAL"
    manifest = {
        "schema_version": 1,
        "crawl_status": status,
        "evidence_label": "OBSERVED",
        "provider": "Pinax",
        "network": "BSC Mainnet",
        "chain_id": CHAIN_ID,
        "started_at_utc": crawl_started,
        "finalized_block": finalized_marker,
        "requested_block_range": {"start": start_number, "end": end_number},
        "requested_blocks": args.blocks,
        "retrieved_blocks": len(blocks),
        "candidate": candidate,
        "trace": trace_result,
        "integrity": integrity,
        "request_accounting": {
            "pinax_requests": pinax.request_count,
            "public_rpc_requests": public.request_count,
            "retries": pinax.retry_count + public.retry_count,
            "max_calls": budget.limit,
        },
        "failures": failures,
        "files": file_records(output),
        "finished_at_utc": utc_now(),
    }
    write_json(output / "manifest.json", manifest)

    crawl_result = {
        "status": status,
        "requested_blocks": args.blocks,
        "retrieved_blocks": len(blocks),
        "receipt_modes": sorted({mode for _, mode, _ in receipts_by_block.values()}),
        "integrity": integrity,
        "failures": failures,
    }
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text(
        report_markdown(
            preflight_result,
            crawl_result=crawl_result,
            call_counts={
                "pinax": pinax.request_count,
                "public": public.request_count,
                "retries": pinax.retry_count + public.retry_count,
            },
        ),
        encoding="utf-8",
    )
    print(f"crawl={status} blocks={len(blocks)}/{args.blocks} output={output} report={report_path}")
    return 0 if status == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
