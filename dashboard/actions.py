"""Explicit dashboard operations backed by existing library write helpers."""

from typing import Literal
from pydantic import BaseModel, ConfigDict, Field, StrictBool, model_validator


class Action(BaseModel):
    model_config = ConfigDict(extra="forbid")
    operation: Literal["rename", "internet", "limit", "clear_limit", "wifi", "reboot"]
    confirmed: Literal[True]
    mac: str | None = Field(default=None, pattern=r"^(?:[0-9a-fA-F]{2}:){5}[0-9a-fA-F]{2}$")
    name: str = Field(default="", max_length=128)
    device_type: str = Field(default="other", min_length=1, max_length=64)
    brand: str = Field(default="undefined", min_length=1, max_length=64)
    blocked: StrictBool | None = None
    download_mbps: float | None = Field(default=None, ge=0, le=100000, allow_inf_nan=False)
    upload_mbps: float | None = Field(default=None, ge=0, le=100000, allow_inf_nan=False)
    config: dict | None = Field(default=None, repr=False)

    @model_validator(mode="before")
    @classmethod
    def explicit_confirmation(cls, data):
        if isinstance(data, dict) and data.get("confirmed") is not True:
            raise ValueError("Explicit confirmation is required")
        return data


async def execute(client, action):
    op = action.operation
    if op in ("rename", "internet", "limit", "clear_limit") and not action.mac:
        raise ValueError("Select a client MAC address")
    if op == "rename":
        if not action.name.strip():
            raise ValueError("Enter a client name")
        return await client.set_client_name(
            action.mac, action.name, device_type=action.device_type, brand=action.brand
        )
    if op == "internet":
        if action.blocked is None:
            raise ValueError("Select block or unblock")
        return await client.set_client_internet_blocked(
            action.mac, action.blocked, name=action.name
        )
    if op == "limit":
        if action.download_mbps is None or action.upload_mbps is None:
            raise ValueError("Enter both limits in Mbps")
        return await client.set_client_rate_limit(
            action.mac, download_mbps=action.download_mbps, upload_mbps=action.upload_mbps
        )
    if op == "clear_limit":
        return await client.clear_client_rate_limit(action.mac)
    if op == "wifi":
        if not action.config:
            raise ValueError("Supply a Wi-Fi configuration object")
        return await client.set_wifi_config(action.config)
    return await client.reboot()
