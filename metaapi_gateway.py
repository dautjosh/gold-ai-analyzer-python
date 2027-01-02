"""Read-only MetaApi bridge for the configured JustMarkets demo account.

This module deliberately exposes no order-placement methods. Execution is a
separate, explicitly armed feature and is not enabled by this integration step.
"""
from __future__ import annotations

import asyncio
import os
from typing import Any


class MetaApiConfigurationError(RuntimeError):
    pass


def _required_env(name: str) -> str:
    value = os.getenv(name, "").strip()
    if not value:
        raise MetaApiConfigurationError(f"Missing Render environment variable: {name}")
    return value


async def _read_account_snapshot() -> dict[str, Any]:
    token = _required_env("METAAPI_TOKEN")
    account_id = _required_env("METAAPI_ACCOUNT_ID")
    expected_server = os.getenv("METAAPI_EXPECTED_SERVER", "JustMarkets-Demo").strip()
    symbol = os.getenv("METAAPI_SYMBOL", "XAUUSDm").strip()

    if expected_server != "JustMarkets-Demo":
        raise MetaApiConfigurationError(
            "This bridge is restricted to the configured JustMarkets-Demo server."
        )
    if symbol != "XAUUSDm":
        raise MetaApiConfigurationError(
            "This bridge is restricted to the XAUUSDm demo symbol."
        )

    try:
        from metaapi_cloud_sdk import MetaApi
    except ImportError as exc:
        raise MetaApiConfigurationError(
            "MetaApi SDK is not installed. Deploy the MetaApi dependency first."
        ) from exc

    api = MetaApi(token=token)
    connection = None
    try:
        account = await api.metatrader_account_api.get_account(account_id)
        server_name = str(getattr(account, "server", "") or "")
        state = str(getattr(account, "state", "") or "").upper()

        # Hard stop: never accept a different server/account configuration.
        if server_name != expected_server:
            raise MetaApiConfigurationError(
                "MetaApi account server does not match the approved demo server."
            )
        if state and state != "DEPLOYED":
            raise MetaApiConfigurationError(
                f"MetaApi account is not deployed (state: {state})."
            )

        connection = account.get_rpc_connection()
        await connection.connect()
        # MetaApi can report the account as DEPLOYED while the terminal RPC
        # subscription is still unavailable. Bound synchronization separately
        # so the dashboard can return a useful result instead of spinning.
        try:
            await asyncio.wait_for(connection.wait_synchronized(), timeout=18)
        except asyncio.TimeoutError as exc:
            raise RuntimeError(
                "MetaApi account is deployed, but its MT5 RPC session did not synchronize within 18 seconds. "
                "Check the account's MetaApi region and broker connection, then retry."
            ) from exc

        account_info = await connection.get_account_information()
        positions = await connection.get_positions()
        price = await connection.get_symbol_price(symbol=symbol)
        specification = await connection.get_symbol_specification(symbol=symbol)

        info_server = str(
            account_info.get("server", account_info.get("serverName", server_name))
        )
        if info_server and info_server != expected_server:
            raise MetaApiConfigurationError(
                "Connected terminal server does not match the approved demo server."
            )

        return {
            "status": "CONNECTED",
            "account_id": account_id,
            "server": expected_server,
            "symbol": symbol,
            "account": {
                "currency": account_info.get("currency"),
                "balance": account_info.get("balance"),
                "equity": account_info.get("equity"),
                "margin": account_info.get("margin"),
                "free_margin": account_info.get("freeMargin"),
                "leverage": account_info.get("leverage"),
                "trade_allowed": account_info.get("tradeAllowed"),
                "investor_mode": account_info.get("investorMode"),
            },
            "positions": [
                {
                    "id": str(p.get("id", p.get("ticket", ""))),
                    "symbol": p.get("symbol"),
                    "type": p.get("type"),
                    "volume": p.get("volume"),
                    "open_price": p.get("openPrice"),
                    "current_price": p.get("currentPrice"),
                    "stop_loss": p.get("stopLoss"),
                    "take_profit": p.get("takeProfit"),
                    "profit": p.get("profit"),
                }
                for p in positions
            ],
            "price": {
                "bid": price.get("bid"),
                "ask": price.get("ask"),
                "time": price.get("time"),
                "broker_time": price.get("brokerTime"),
            },
            "specification": {
                "min_volume": specification.get("minVolume"),
                "max_volume": specification.get("maxVolume"),
                "volume_step": specification.get("volumeStep"),
                "digits": specification.get("digits"),
                "trade_mode": specification.get("tradeMode"),
                "min_stop_distance": specification.get("stopsLevel"),
            },
            "execution_enabled": False,
            "note": "Read-only connection check. No broker orders can be sent by this bridge.",
        }
    finally:
        if connection is not None:
            try:
                await connection.close()
            except Exception:
                pass
        try:
            api.close()
        except Exception:
            pass


def get_metaapi_snapshot(timeout_seconds: int = 45) -> dict[str, Any]:
    """Run a bounded, read-only account check from the synchronous Flask app."""
    try:
        return asyncio.run(asyncio.wait_for(
            _read_account_snapshot(), timeout=timeout_seconds
        ))
    except MetaApiConfigurationError:
        raise
    except asyncio.TimeoutError as exc:
        raise RuntimeError("MetaApi connection check timed out.") from exc
    except Exception as exc:
        # Avoid returning SDK exception payloads that could contain account data.
        raise RuntimeError(f"MetaApi connection check failed: {type(exc).__name__}.") from exc
