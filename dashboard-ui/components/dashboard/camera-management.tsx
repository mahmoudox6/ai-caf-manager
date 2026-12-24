"use client";

import { useState } from "react";
import Image from "next/image";
import { useDashboardData } from "@/components/dashboard/data-context";
import { useDashboardNavigation } from "@/components/dashboard/navigation-context";
import {
  useCameras,
  type CameraEntry,
  type CameraPurpose,
  type CameraSourceType,
} from "@/hooks/use-cameras";
import { responseError } from "@/lib/api-client";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { useI18n } from "@/lib/i18n";
import { formatDateTime } from "@/lib/format";

interface CameraForm {
  camera_id: string;
  camera_name: string;
  location_id: string;
  source_type: CameraSourceType;
  device_index: string;
  recorder_name: string;
  channel_number: string;
  source_reference: string;
  purpose: CameraPurpose;
}

const initialForm = (locationId: string): CameraForm => ({
  camera_id: "",
  camera_name: "",
  location_id: locationId,
  source_type: "usb",
  device_index: "0",
  recorder_name: "",
  channel_number: "1",
  source_reference: "",
  purpose: "entrance",
});

export function CameraManagement() {
  const { locationId, setLocationId, locations } = useDashboardData();
  const { locale, t } = useI18n();
  const { setActivePage } = useDashboardNavigation();
  const { cameras, previews, loading, error: loadError, refresh: loadCameras } =
    useCameras(locationId, 5000, t("cameraLoadError"));
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [wizardOpen, setWizardOpen] = useState(false);
  const [step, setStep] = useState(1);
  const [editing, setEditing] = useState(false);
  const [previewTest, setPreviewTest] = useState<string | null>(null);
  const [form, setForm] = useState<CameraForm>(() => initialForm(locationId));

  const updateForm = <K extends keyof CameraForm>(key: K, value: CameraForm[K]) => {
    setForm((current) => ({ ...current, [key]: value }));
  };

  const openNewWizard = () => {
    setForm(initialForm(locationId));
    setStep(1);
    setEditing(false);
    setPreviewTest(null);
    setError(null);
    setNotice(null);
    setWizardOpen(true);
  };

  const editCamera = (camera: CameraEntry) => {
    setForm({
      camera_id: camera.camera_id,
      camera_name: camera.camera_name,
      location_id: camera.location_id,
      source_type: camera.source_type,
      device_index: camera.device_index === null ? "" : String(camera.device_index),
      recorder_name: camera.recorder_name ?? "",
      channel_number: camera.channel_number === null ? "" : String(camera.channel_number),
      source_reference: "",
      purpose: camera.purpose,
    });
    setStep(1);
    setEditing(true);
    setPreviewTest(null);
    setError(null);
    setWizardOpen(true);
  };

  const sourcePayload = () => ({
    source_type: form.source_type,
    ...(form.source_type === "usb"
      ? { device_index: Number(form.device_index) }
      : {
          recorder_name: form.recorder_name,
          channel_number: Number(form.channel_number),
          source_reference: form.source_reference,
        }),
  });

  const testPreview = async () => {
    setBusy(true);
    setError(null);
    setPreviewTest(null);
    try {
      const response = await fetch("/api/cameras/preview-test", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          ...sourcePayload(),
          camera_id: form.camera_id || undefined,
          location_id: form.location_id,
        }),
      });
      const payload = (await response.json()) as {
        frame_base64?: string;
        error?: string;
      };
      if (!response.ok) throw new Error(payload.error ?? t("cameraPreviewError"));
      setPreviewTest(payload.frame_base64 ?? null);
      setNotice(t("cameraPreviewAvailable"));
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : t("cameraPreviewError"));
    } finally {
      setBusy(false);
    }
  };

  const saveCamera = async () => {
    setBusy(true);
    setError(null);
    setNotice(null);
    try {
      const response = await fetch("/api/cameras", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          ...form,
          ...sourcePayload(),
          camera_id: form.camera_id || undefined,
          device_index: form.source_type === "usb" ? Number(form.device_index) : null,
          channel_number: form.source_type === "dvr_nvr"
            ? Number(form.channel_number)
            : null,
          location_id: form.location_id,
          enabled: true,
        }),
      });
      if (!response.ok) throw await responseError(response, t("cameraSaveError"));
      const payload = (await response.json()) as { camera: CameraEntry };
      setWizardOpen(false);
      setNotice(t("cameraSavedRestart"));
      await loadCameras();
      setLocationId(payload.camera.location_id);
      window.sessionStorage.setItem("camera-calibrate", JSON.stringify({
        cameraId: payload.camera.camera_id,
        locationId: payload.camera.location_id,
      }));
      setActivePage("calibration");
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : t("cameraSaveError"));
    } finally {
      setBusy(false);
    }
  };

  const toggleCamera = async (camera: CameraEntry) => {
    setBusy(true);
    setError(null);
    try {
      const response = camera.enabled
        ? await fetch(
            `/api/cameras?location_id=${encodeURIComponent(locationId)}&camera_id=${encodeURIComponent(camera.camera_id)}`,
            { method: "DELETE" },
          )
        : await fetch("/api/cameras", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({
              camera_id: camera.camera_id,
              camera_name: camera.camera_name,
              location_id: camera.location_id,
              source_type: camera.source_type,
              device_index: camera.device_index,
              recorder_name: camera.recorder_name,
              channel_number: camera.channel_number,
              purpose: camera.purpose,
              enabled: true,
            }),
          });
      if (!response.ok) throw await responseError(response, t("cameraSaveError"));
      setNotice(t("cameraSavedRestart"));
      await loadCameras();
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : t("cameraSaveError"));
    } finally {
      setBusy(false);
    }
  };

  const openCalibration = (camera: CameraEntry) => {
    setLocationId(camera.location_id);
    window.sessionStorage.setItem("camera-calibrate", JSON.stringify({
      cameraId: camera.camera_id,
      locationId: camera.location_id,
    }));
    setActivePage("calibration");
  };

  const statusLabel = (status: CameraEntry["connection_status"]) => ({
    healthy: t("connected"),
    reconnecting: t("cameraReconnecting"),
    offline: t("offline"),
    disabled: t("cameraDisabled"),
    restart_required: t("cameraRestartRequired"),
  })[status];

  const purposeLabel = (purpose: CameraPurpose) => ({
    entrance: t("entranceCamera"),
    seating: t("seatingZones"),
    ai_sales: t("aiSalesMonitor"),
  })[purpose];

  const statusClass = (status: CameraEntry["connection_status"]) => (
    status === "healthy"
      ? "bg-success/10 text-success"
      : status === "reconnecting" || status === "restart_required"
        ? "bg-warning/10 text-warning"
        : "bg-muted text-muted-foreground"
  );

  const stepTitles = [
    t("cameraSourceType"),
    t("cameraIdentity"),
    t("cameraSourceDetails"),
    t("cameraPreview"),
    t("cameraPurpose"),
    t("cameraSaveAndCalibrate"),
  ];

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <p className="max-w-3xl text-sm text-muted-foreground">
          {t("cameraManagementDescription")}
        </p>
        <Button onClick={openNewWizard}>{t("addCamera")}</Button>
      </div>

      {(error || loadError) && (
        <p className="rounded-lg border border-destructive/30 p-3 text-sm text-destructive" role="alert">
          {error || loadError}
        </p>
      )}
      {notice && <p className="rounded-lg border border-success/30 p-3 text-sm text-success" role="status">{notice}</p>}

      {loading ? (
        <p className="rounded-xl border bg-card p-5 text-sm text-muted-foreground">{t("loading")}</p>
      ) : cameras.length === 0 ? (
        <div className="rounded-xl border border-dashed bg-card p-8 text-center">
          <h2 className="font-semibold">{t("cameraEmptyTitle")}</h2>
          <p className="mx-auto mt-2 max-w-lg text-sm text-muted-foreground">
            {t("cameraEmptyDescription")}
          </p>
          <Button className="mt-4" onClick={openNewWizard}>{t("addCamera")}</Button>
        </div>
      ) : (
        <div className="grid gap-4 md:grid-cols-2 2xl:grid-cols-3">
          {cameras.map((camera) => {
            const preview = previews[camera.camera_id];
            const previewUrl = preview?.frame_base64
              ? `data:image/jpeg;base64,${preview.frame_base64}`
              : null;
            return (
              <article key={camera.camera_id} className="overflow-hidden rounded-xl border bg-card">
                <div className="relative aspect-video bg-muted">
                  {previewUrl ? (
                    <Image
                      src={previewUrl}
                      alt={`${t("cameraPreview")} — ${camera.camera_name}`}
                      fill
                      unoptimized
                      sizes="(max-width: 768px) 100vw, 50vw"
                      className="object-contain"
                    />
                  ) : (
                    <div className="flex h-full items-center justify-center px-4 text-center text-sm text-muted-foreground">
                      {camera.connection_status === "reconnecting"
                        ? t("cameraReconnecting")
                        : t("cameraNoRecentFrames")}
                    </div>
                  )}
                  <span className={`absolute end-3 top-3 rounded-full px-2.5 py-1 text-xs font-medium ${statusClass(camera.connection_status)}`}>
                    {statusLabel(camera.connection_status)}
                  </span>
                </div>
                <div className="space-y-3 p-4">
                  <div className="flex items-start justify-between gap-3">
                    <div className="min-w-0">
                      <h2 className="truncate font-semibold">{camera.camera_name}</h2>
                      <p className="truncate text-xs text-muted-foreground">{camera.camera_id}</p>
                    </div>
                    <span className="rounded-md border px-2 py-1 text-xs">
                      {camera.source_type === "usb" ? t("usbCamera") : t("dvrNvr")}
                    </span>
                  </div>
                  <dl className="grid grid-cols-2 gap-2 text-sm">
                    <div>
                      <dt className="text-xs text-muted-foreground">{t("location")}</dt>
                      <dd>{locations.find((item) => item.location_id === camera.location_id)?.name ?? camera.location_id}</dd>
                    </div>
                    <div>
                      <dt className="text-xs text-muted-foreground">{t("cameraPurpose")}</dt>
                      <dd>{purposeLabel(camera.purpose)}</dd>
                    </div>
                    {camera.source_type === "dvr_nvr" && (
                      <div>
                        <dt className="text-xs text-muted-foreground">{t("channelNumber")}</dt>
                        <dd>{camera.recorder_name} · {camera.channel_number}</dd>
                      </div>
                    )}
                    <div>
                      <dt className="text-xs text-muted-foreground">{t("lastFrame")}</dt>
                      <dd className="text-xs">
                        {camera.last_frame_at
                          ? formatDateTime(camera.last_frame_at, locale)
                          : t("noFrame")}
                      </dd>
                    </div>
                  </dl>
                  {camera.connection_status === "restart_required" && (
                    <p className="text-xs text-warning">{t("cameraRestartHelp")}</p>
                  )}
                  <div className="flex flex-wrap gap-2 border-t pt-3">
                    <Button size="sm" variant="outline" onClick={() => editCamera(camera)} disabled={busy}>
                      {t("edit")}
                    </Button>
                    <Button size="sm" variant="outline" onClick={() => openCalibration(camera)}>
                      {t("cameraCalibration")}
                    </Button>
                    <Button size="sm" variant="ghost" onClick={() => void toggleCamera(camera)} disabled={busy}>
                      {camera.enabled ? t("cameraDisable") : t("cameraEnable")}
                    </Button>
                  </div>
                </div>
              </article>
            );
          })}
        </div>
      )}

      {wizardOpen && (
        <div className="fixed inset-0 z-50 flex items-center justify-center overflow-y-auto bg-black/50 p-3 sm:p-6">
          <section
            role="dialog"
            aria-modal="true"
            aria-labelledby="camera-wizard-title"
            className="my-auto w-full max-w-2xl rounded-xl border bg-background p-4 shadow-xl sm:p-6"
          >
            <div className="flex items-start justify-between gap-4">
              <div>
                <h2 id="camera-wizard-title" className="text-lg font-semibold">
                  {editing ? t("editCamera") : t("addCamera")}
                </h2>
                <p className="mt-1 text-sm text-muted-foreground">
                  {t("cameraStep")} {step}/6 · {stepTitles[step - 1]}
                </p>
              </div>
              <Button variant="ghost" size="sm" onClick={() => setWizardOpen(false)}>
                {t("cancel")}
              </Button>
            </div>
            <div className="mt-4 flex gap-1" aria-hidden="true">
              {stepTitles.map((title, index) => (
                <span
                  key={title}
                  className={`h-1.5 flex-1 rounded-full ${index < step ? "bg-primary" : "bg-muted"}`}
                />
              ))}
            </div>

            <div className="mt-5 min-h-56 space-y-4">
              {step === 1 && (
                <label className="grid gap-1.5 text-sm">
                  <span>{t("cameraSourceType")}</span>
                  <select
                    value={form.source_type}
                    onChange={(event) => {
                      updateForm("source_type", event.target.value as CameraSourceType);
                      setPreviewTest(null);
                    }}
                    className="h-10 rounded-md border bg-background px-3"
                  >
                    <option value="usb">{t("usbCamera")}</option>
                    <option value="dvr_nvr">{t("dvrNvr")}</option>
                  </select>
                </label>
              )}
              {step === 2 && (
                <div className="grid gap-4 sm:grid-cols-2">
                  <label className="grid gap-1.5 text-sm">
                    <span>{t("cameraName")}</span>
                    <Input value={form.camera_name} onChange={(event) => updateForm("camera_name", event.target.value)} />
                  </label>
                  <label className="grid gap-1.5 text-sm">
                    <span>{t("location")}</span>
                    <select
                      value={form.location_id}
                      onChange={(event) => updateForm("location_id", event.target.value)}
                      disabled={editing}
                      className="h-10 rounded-md border bg-background px-3"
                    >
                      {locations.map((location) => (
                        <option key={location.location_id} value={location.location_id}>
                          {location.name}
                        </option>
                      ))}
                    </select>
                    {editing && (
                      <span className="text-xs text-muted-foreground">
                        {t("cameraLocationCannotMove")}
                      </span>
                    )}
                  </label>
                </div>
              )}
              {step === 3 && (
                form.source_type === "usb" ? (
                  <label className="grid gap-1.5 text-sm sm:max-w-xs">
                    <span>{t("usbDeviceIndex")}</span>
                    <Input
                      type="number"
                      min="0"
                      max="999"
                      value={form.device_index}
                      onChange={(event) => updateForm("device_index", event.target.value)}
                    />
                  </label>
                ) : (
                  <div className="grid gap-4 sm:grid-cols-2">
                    <label className="grid gap-1.5 text-sm">
                      <span>{t("recorderName")}</span>
                      <Input value={form.recorder_name} onChange={(event) => updateForm("recorder_name", event.target.value)} />
                    </label>
                    <label className="grid gap-1.5 text-sm">
                      <span>{t("channelNumber")}</span>
                      <Input
                        type="number"
                        min="1"
                        max="4096"
                        value={form.channel_number}
                        onChange={(event) => updateForm("channel_number", event.target.value)}
                      />
                    </label>
                    <label className="grid gap-1.5 text-sm sm:col-span-2">
                      <span>{t("rtspSourceUrl")}</span>
                      <Input
                        type="password"
                        autoComplete="new-password"
                        value={form.source_reference}
                        onChange={(event) => updateForm("source_reference", event.target.value)}
                        placeholder={editing ? t("rtspLeaveBlankToKeep") : "rtsp://…"}
                      />
                      <span className="text-xs text-muted-foreground">{t("rtspCredentialNotice")}</span>
                    </label>
                  </div>
                )
              )}
              {step === 4 && (
                <div className="space-y-3">
                  {previewTest ? (
                    <div className="relative aspect-video overflow-hidden rounded-lg border bg-muted">
                      <Image
                        src={`data:image/jpeg;base64,${previewTest}`}
                        alt={t("cameraPreview")}
                        fill
                        unoptimized
                        className="object-contain"
                      />
                    </div>
                  ) : (
                    <p className="rounded-lg border border-dashed p-6 text-center text-sm text-muted-foreground">
                      {t("cameraPreviewInstruction")}
                    </p>
                  )}
                  <Button variant="outline" onClick={() => void testPreview()} disabled={busy}>
                    {busy ? t("testingCamera") : t("testCameraPreview")}
                  </Button>
                </div>
              )}
              {step === 5 && (
                <label className="grid gap-1.5 text-sm sm:max-w-sm">
                  <span>{t("cameraPurpose")}</span>
                  <select
                    value={form.purpose}
                    onChange={(event) => updateForm("purpose", event.target.value as CameraPurpose)}
                    className="h-10 rounded-md border bg-background px-3"
                  >
                    <option value="entrance">{t("entranceCamera")}</option>
                    <option value="seating">{t("seatingZones")}</option>
                    <option value="ai_sales">{t("aiSalesMonitor")}</option>
                  </select>
                </label>
              )}
              {step === 6 && (
                <div className="rounded-lg border p-4 text-sm">
                  <h3 className="font-semibold">{form.camera_name || t("cameraName")}</h3>
                  <p className="mt-2 text-muted-foreground">
                    {form.source_type === "usb"
                      ? `${t("usbCamera")} · ${t("usbDeviceIndex")}: ${form.device_index}`
                      : `${t("dvrNvr")} · ${form.recorder_name} · ${t("channelNumber")}: ${form.channel_number}`}
                  </p>
                  <p className="mt-1 text-muted-foreground">{t("location")}: {locations.find((item) => item.location_id === form.location_id)?.name}</p>
                  <p className="mt-1 text-muted-foreground">{t("cameraPurpose")}: {purposeLabel(form.purpose)}</p>
                  <p className="mt-3 text-xs text-muted-foreground">{t("cameraSaveSummary")}</p>
                </div>
              )}
              {error && <p className="text-sm text-destructive" role="alert">{error}</p>}
            </div>

            <div className="mt-6 flex flex-wrap justify-between gap-2 border-t pt-4">
              <Button variant="outline" onClick={() => setStep((current) => Math.max(1, current - 1))} disabled={step === 1 || busy}>
                {t("back")}
              </Button>
              {step < 6 ? (
                <Button
                  onClick={() => {
                    if (step === 2 && !form.camera_name.trim()) {
                      setError(t("cameraNameRequired"));
                      return;
                    }
                    if (
                      step === 3
                      && form.source_type === "dvr_nvr"
                      && !editing
                      && !form.source_reference.trim()
                    ) {
                      setError(t("rtspRequired"));
                      return;
                    }
                    setError(null);
                    setStep((current) => current + 1);
                  }}
                  disabled={busy}
                >
                  {t("next")}
                </Button>
              ) : (
                <Button onClick={() => void saveCamera()} disabled={busy || !form.camera_name.trim()}>
                  {busy ? t("saving") : t("saveAndCalibrate")}
                </Button>
              )}
            </div>
          </section>
        </div>
      )}
    </div>
  );
}
