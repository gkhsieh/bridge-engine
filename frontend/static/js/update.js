// Checks once, on page load, whether a newer version is published on
// GitHub Releases than this build's own (see backend/app/domain/updater.py)
// and shows a button in the header if so. Also fills in the header's own
// version tag from the SAME response -- current_version is always present
// regardless of whether the GitHub check itself succeeded (see
// routes_update.py), so this needs no separate request. Silently does
// nothing else on failure (no internet, GitHub unreachable, etc.) -- the
// update check is unprompted, not something the user asked for, so it
// should never interrupt anything.

let updateDownloadUrl = null;

Api.checkForUpdate()
  .then((info) => {
    if (info.current_version) {
      document.getElementById("app-version").textContent = `v${info.current_version}`;
    }
    if (!info.update_available || !info.download_url) return;
    updateDownloadUrl = info.download_url;
    const button = document.getElementById("update-available-button");
    button.textContent = `Update available (v${info.latest_version})`;
    button.hidden = false;
  })
  .catch(() => {
    // No internet, GitHub unreachable, etc. -- not worth surfacing.
  });

document.getElementById("update-available-button").addEventListener("click", (e) => {
  if (!updateDownloadUrl) return;
  const button = e.currentTarget;
  button.disabled = true;
  button.textContent = "Downloading update...";
  Api.installUpdate(updateDownloadUrl)
    .then(() => {
      // The backend process exits shortly after responding (see
      // routes_update.py) so the installer it just launched can overwrite
      // this app's own running files -- Inno Setup relaunches the updated
      // app automatically once install finishes, so there's nothing left
      // for this window to do but wait to be closed out from under it.
      button.textContent = "Restarting to install...";
    })
    .catch((err) => {
      button.disabled = false;
      button.textContent = "Update available";
      const detail = err.body && err.body.detail ? err.body.detail : err.message;
      alert(`Couldn't install the update: ${detail}`);
    });
});
