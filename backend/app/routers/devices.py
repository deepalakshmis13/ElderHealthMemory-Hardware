"""Phase 4 routes.

- Caretaker side (user JWT, requires `manage`): list, pair, revoke devices.
- Device side (/api/device/v1, device token): register, claim, config, upcoming
  doses, events, heartbeat, status. See docs/PHASE4.md for the protocol.
"""

from beanie import PydanticObjectId
from fastapi import APIRouter, Depends, Header, Query, Request, Response, status
from fastapi.responses import JSONResponse

from app.core.deps import get_current_user
from app.core.errors import AppError
from app.core.device_auth import get_current_device
from app.models.device import Device
from app.models.user import User
from app.schemas.devices import (
    ClaimRequest,
    ClaimResponse,
    DeviceCommandIn,
    DeviceCommandOut,
    DeviceConfig,
    DeviceDoseOut,
    DeviceOut,
    DeviceStatusOut,
    EventBatch,
    EventBatchResult,
    FirebaseTokenOut,
    HeartbeatIn,
    HeartbeatResult,
    PairRequest,
    RegisterRequest,
    RegisterResponse,
    RevokeRequest,
)
from app.services import device_service as svc

my_devices = APIRouter(prefix="/devices", tags=["devices"])
patient_devices = APIRouter(prefix="/patients/{patient_id}/devices", tags=["devices"])
device_api = APIRouter(prefix="/device/v1", tags=["device API"])


# ---------------------------------------------------------------- caretaker side

@my_devices.get("", response_model=list[DeviceOut])
async def list_my_devices(user: User = Depends(get_current_user)) -> list[DeviceOut]:
    """Devices of all patients the current user manages."""
    return await svc.list_my_devices(user)


@patient_devices.get("", response_model=list[DeviceOut])
async def list_patient_devices(patient_id: PydanticObjectId, user: User = Depends(get_current_user)) -> list[DeviceOut]:
    return await svc.list_patient_devices(user, patient_id)


@patient_devices.post("/pair", response_model=DeviceOut, status_code=status.HTTP_201_CREATED)
async def pair_device(
    patient_id: PydanticObjectId, data: PairRequest, request: Request, user: User = Depends(get_current_user)
) -> DeviceOut:
    """Enter the 6-digit code shown on the device. Requires `manage`."""
    return await svc.pair(user, patient_id, data, request.app.state.pairing_throttle)


@patient_devices.post("/{device_id}/revoke", response_model=DeviceOut)
async def revoke_device(
    patient_id: PydanticObjectId, device_id: PydanticObjectId, data: RevokeRequest,
    user: User = Depends(get_current_user),
) -> DeviceOut:
    """The device's token stops working immediately. History is kept."""
    return await svc.revoke(user, patient_id, device_id, data)


@patient_devices.post("/{device_id}/commands", response_model=DeviceCommandOut, status_code=status.HTTP_202_ACCEPTED)
async def send_command(
    patient_id: PydanticObjectId, device_id: PydanticObjectId, data: DeviceCommandIn,
    user: User = Depends(get_current_user),
) -> DeviceCommandOut:
    """sync_now | identify, delivered through Firebase (needs FIREBASE_ENABLED)."""
    cmd_id, at = await svc.send_command(user, patient_id, device_id, data.type)
    return DeviceCommandOut(command_id=cmd_id, type=data.type, created_at=at, delivery="firebase")


# ---------------------------------------------------------------- device side

@device_api.post("/register", response_model=RegisterResponse, status_code=status.HTTP_201_CREATED)
async def register(data: RegisterRequest, request: Request) -> RegisterResponse:
    """First boot / unpaired: get a pairing code to show and a claim secret to keep."""
    return await svc.register(data, request.app.state.device_register_throttle)


@device_api.post("/claim", response_model=ClaimResponse)
async def claim(data: ClaimRequest) -> JSONResponse:
    """Poll every 10 s: 202 while waiting, 200 with the device token once paired."""
    code, body = await svc.claim(data)
    return JSONResponse(status_code=code, content=body.model_dump(mode="json"))


@device_api.get("/config", response_model=DeviceConfig, responses={304: {"description": "Config unchanged"}})
async def get_config(
    response: Response,
    if_none_match: str | None = Header(None),
    device: Device = Depends(get_current_device),
):
    latest = await svc.latest_config_version(device)
    etag = f'"{latest}"'
    if if_none_match is not None and if_none_match.strip().removeprefix("W/").strip('"') == str(latest):
        return Response(status_code=status.HTTP_304_NOT_MODIFIED, headers={"ETag": etag})
    response.headers["ETag"] = etag
    return await svc.build_config(device)


@device_api.get("/audio/{recording_id}", responses={200: {"content": {"audio/wav": {}}}})
async def device_audio(recording_id: str, device: Device = Depends(get_current_device)) -> Response:
    """Phase 5: download one family voice clip (16 kHz 16-bit mono WAV) listed in this device's
    audio_manifest. Check size and the X-Content-SHA256 header before replacing a cached file."""
    from app.services import storage, voice_service

    v = await voice_service.device_audio(device, recording_id)
    return Response(content=storage.read_bytes(v.device_key), media_type="audio/wav", headers={  # type: ignore[arg-type]
        "X-Content-SHA256": v.sha256, "ETag": f'"{v.sha256}"', "Cache-Control": "no-store",
    })


@device_api.get("/doses/upcoming", response_model=list[DeviceDoseOut])
async def upcoming(hours: int = Query(24, ge=1, le=48), device: Device = Depends(get_current_device)) -> list[DeviceDoseOut]:
    return await svc.upcoming(device, hours)


@device_api.post("/events", response_model=EventBatchResult)
async def upload_events(batch: EventBatch, device: Device = Depends(get_current_device)) -> EventBatchResult:
    """Up to 50 events. Delete from the local queue every id in `accepted` and
    `duplicates`; ids in `rejected` will never be accepted (keep them in a log)."""
    return await svc.receive_events(device, batch)


@device_api.post("/heartbeat", response_model=HeartbeatResult)
async def heartbeat(data: HeartbeatIn, device: Device = Depends(get_current_device)) -> HeartbeatResult:
    return await svc.heartbeat(device, data)


@device_api.post("/firebase-token", response_model=FirebaseTokenOut)
async def firebase_token(device: Device = Depends(get_current_device)) -> FirebaseTokenOut:
    """Exchange the device token for a short-lived Firebase custom token scoped to
    this device (uid device_<device_id>). 503 when Firebase is not configured."""
    from app.services import firebase_bridge
    from app.services.realtime import RealtimeError

    try:
        return FirebaseTokenOut(**await firebase_bridge.custom_token_for(device))
    except RealtimeError as exc:
        configured = str(exc) != "not_configured"
        raise AppError(status.HTTP_503_SERVICE_UNAVAILABLE,
                       "realtime_unavailable" if configured else "realtime_not_enabled",
                       "Firebase is not reachable right now." if configured
                       else "Firebase is not configured on this server; use the HTTPS device API.") from exc


@device_api.get("/status", response_model=DeviceStatusOut)
async def device_status(device: Device = Depends(get_current_device)) -> DeviceStatusOut:
    return await svc.device_status(device)
