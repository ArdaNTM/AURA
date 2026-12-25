export type ManagedAppStart = { app_id: string; state: "running" | "approval_required"; approval_id: string | null };

export function managedAppStartRequest(appId: string, receipt: string | null) {
  if (!/^[a-z][a-z0-9_-]{0,47}$/.test(appId)) throw new Error("Geçerli bir yönetilen uygulama kimliği gir.");
  if (receipt !== null && !/^[a-zA-Z0-9:_-]{1,128}$/.test(receipt)) throw new Error("Onay kaydı geçersiz.");
  return {
    path: "/api/runtime/managed-apps/" + appId + "/start",
    body: receipt === null ? {} : { approval_id: receipt },
  };
}

export function checkedManagedAppStart(value: unknown, appId: string, requestedApproval: string | null): ManagedAppStart {
  if (value === null || typeof value !== "object" || !("app_id" in value) || value.app_id !== appId
      || !("state" in value) || !("approval_id" in value)) throw new Error("Yanıt doğrulanamadı.");
  if (value.state === "approval_required" && requestedApproval === null && typeof value.approval_id === "string"
      && /^[a-zA-Z0-9:_-]{1,128}$/.test(value.approval_id)) {
    return { app_id: appId, state: value.state, approval_id: value.approval_id };
  }
  if (value.state === "running" && requestedApproval !== null && value.approval_id === null) {
    return { app_id: appId, state: value.state, approval_id: null };
  }
  throw new Error("Uygulama sonucu veya bağımsız onay doğrulanamadı.");
}
