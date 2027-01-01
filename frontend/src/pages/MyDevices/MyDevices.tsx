// src/pages/MyDevices/MyDevices.tsx
import React, { useState } from "react";
import { useNavigate } from "react-router-dom";
import "./MyDevices.css";
import { useMyDevices, type UserDevice } from "./useMyDevices";

export default function MyDevices() {
  const navigate = useNavigate();
  const { devices, loading, activating, removing, activateDevice, removeDevice, resolveImageUrl } = useMyDevices();

  // Tracks which card is showing the inline confirmation
  const [confirmingId, setConfirmingId] = useState<string | null>(null);

  // Tracks which card is asking "Remove this device?"
  const [removeConfirmId, setRemoveConfirmId] = useState<string | null>(null);
  const [removeError, setRemoveError] = useState<string | null>(null);

  const activeDevice = devices.find((d) => d.is_active);

  const handleRemoveYes = async (userDeviceId: string) => {
    const err = await removeDevice(userDeviceId);
    setRemoveConfirmId(null);
    setRemoveError(err);
  };

  const handleActivateClick = (userDeviceId: string) => {
    setConfirmingId(userDeviceId);
  };

  const handleConfirmYes = async (userDeviceId: string) => {
    setConfirmingId(null);
    await activateDevice(userDeviceId);
  };

  const handleConfirmNo = () => {
    setConfirmingId(null);
  };

  const deviceDisplayName = (d: UserDevice) =>
    [d.brand, d.model, d.variant].filter(Boolean).join(" ");

  return (
    <div className="mydevices-root">
      <div className="mydevices-header">
        <span className="mydevices-title">My Devices</span>
        <div className="mydevices-header-actions">
          <button
            className="mydevices-add-btn"
            type="button"
            onClick={() => navigate("/onboarding/device?from=devices")}
          >
            + Add Device
          </button>
          <button
            className="mydevices-back-btn"
            type="button"
            onClick={() => navigate("/chat")}
          >
            ← Back to Chat
          </button>
        </div>
      </div>

      {loading && <div className="mydevices-empty">Loading...</div>}

      {!loading && devices.length === 0 && (
        // No devices: a clear card in the middle, with its own Add Device button
        <div className="mydevices-empty-card">
          <div className="mydevices-empty-icon">🎸</div>
          <div className="mydevices-empty-title">Add your device to get started</div>
          <div className="mydevices-empty-text">
            Before you start to talk to AI, please add your device.
          </div>
          <button
            className="mydevices-empty-btn"
            type="button"
            onClick={() => navigate("/onboarding/device?from=devices")}
          >
            + Add Device
          </button>
        </div>
      )}

      {removeError && <div className="mydevices-error">{removeError}</div>}

      {!loading && devices.length > 0 && (
        <div className="mydevices-grid">
          {devices.map((device) => {
            const imageUrl = resolveImageUrl(device.image_url);
            const isConfirming = confirmingId === device.user_device_id;
            const isActivating = activating === device.user_device_id;
            const isRemoveConfirming = removeConfirmId === device.user_device_id;
            const isRemoving = removing === device.user_device_id;

            return (
              <div
                key={device.user_device_id}
                className={`device-card-user${device.is_active ? " is-active" : ""}`}
              >
                {device.is_active && (
                  <span className="device-active-badge">Active</span>
                )}

                {/* Image or placeholder */}
                {imageUrl ? (
                  <img
                    className="device-card-image"
                    src={imageUrl}
                    alt={deviceDisplayName(device)}
                  />
                ) : (
                  <div className="device-card-image-placeholder">🎸</div>
                )}

                {/* Info */}
                <div className="device-card-info">
                  <div className="device-card-brand">{device.brand}</div>
                  <div className="device-card-model">{device.model}</div>
                  {device.variant && (
                    <div className="device-card-variant">{device.variant}</div>
                  )}
                </div>

                {/* Actions: Activate only for non-active devices; Remove for every device */}
                {(
                  <div className="device-card-actions">
                    {isConfirming ? (
                      <div className="device-confirm-row">
                        <span className="device-confirm-label">
                          Switch active device to{" "}
                          <strong>{deviceDisplayName(device)}</strong>?
                          {activeDevice && (
                            <><br />Current: <strong>{deviceDisplayName(activeDevice)}</strong></>
                          )}
                        </span>
                        <div className="device-confirm-btns">
                          <button
                            className="device-confirm-yes"
                            type="button"
                            onClick={() => handleConfirmYes(device.user_device_id)}
                            disabled={isActivating}
                          >
                            {isActivating ? "Switching..." : "Yes"}
                          </button>
                          <button
                            className="device-confirm-no"
                            type="button"
                            onClick={handleConfirmNo}
                          >
                            No
                          </button>
                        </div>
                      </div>
                    ) : isRemoveConfirming ? (
                      <div className="device-confirm-row">
                        <span className="device-confirm-label">
                          Remove <strong>{deviceDisplayName(device)}</strong> from your devices?
                          {device.is_active && devices.length > 1 && (
                            <><br />Another device will become active.</>
                          )}
                        </span>
                        <div className="device-confirm-btns">
                          <button
                            className="device-confirm-yes device-remove-yes"
                            type="button"
                            onClick={() => handleRemoveYes(device.user_device_id)}
                            disabled={isRemoving}
                          >
                            {isRemoving ? "Removing..." : "Remove"}
                          </button>
                          <button
                            className="device-confirm-no"
                            type="button"
                            onClick={() => setRemoveConfirmId(null)}
                          >
                            Cancel
                          </button>
                        </div>
                      </div>
                    ) : (
                      <>
                        {!device.is_active && (
                          <button
                            className="device-activate-btn"
                            type="button"
                            onClick={() => handleActivateClick(device.user_device_id)}
                            disabled={!!activating || !!removing}
                          >
                            Activate
                          </button>
                        )}
                        <button
                          className="device-remove-btn"
                          type="button"
                          onClick={() => {
                            setConfirmingId(null);
                            setRemoveError(null);
                            setRemoveConfirmId(device.user_device_id);
                          }}
                          disabled={!!activating || !!removing}
                        >
                          Remove
                        </button>
                      </>
                    )}
                  </div>
                )}
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
}
