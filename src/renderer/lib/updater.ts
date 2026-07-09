import { check } from "@tauri-apps/plugin-updater";
import { ask } from "@tauri-apps/plugin-dialog";

export async function checkForUpdates(silent = true) {
  try {
    const update = await check();
    if (!update) return;

    const yes = await ask(
      `A new version (${update.version}) is available. Would you like to update now?`,
      { title: "Update Available", kind: "info" }
    );

    if (yes) {
      await update.downloadAndInstall();
    }
  } catch (e) {
    if (!silent) throw e;
  }
}
