import { check } from "@tauri-apps/plugin-updater";
import { ask, message } from "@tauri-apps/plugin-dialog";
import { relaunch } from "@tauri-apps/plugin-process";

export async function checkForUpdates(silent = true) {
  let update;
  try {
    update = await check();
  } catch (e) {
    // Offline / update server unreachable: stay quiet at startup
    if (!silent) throw e;
    return;
  }
  if (!update) return;

  const yes = await ask(
    `A new version (${update.version}) is available. Would you like to update now?`,
    { title: "Update Available", kind: "info" }
  );
  if (!yes) return;

  try {
    await update.downloadAndInstall();
  } catch (e) {
    // The user asked for this update, so a failure must be visible
    const reason = e instanceof Error ? e.message : String(e);
    await message(`Update failed: ${reason}`, { title: "Update Failed", kind: "error" });
    return;
  }
  // macOS keeps running the old binary until restarted
  await relaunch();
}
