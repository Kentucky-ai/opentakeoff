// The shell puts the state in the URL fragment: #starting, #moving, #stopping, or #error=…&log=…&detail=….
// No IPC: this page cannot call into the shell, it only displays what the fragment says.
(function () {
  var STATUS = { starting: "Starting…", moving: "Moving the workspace…", stopping: "Stopping…", updating: "Installing the update…" };
  function render() {
    var raw = location.hash.replace(/^#/, "");
    var params = new URLSearchParams(raw);
    var error = params.get("error");
    document.getElementById("busy").hidden = !!error;
    document.getElementById("failed").hidden = !error;
    if (!error) {
      document.getElementById("status").textContent = STATUS[raw] || STATUS.starting;
      return;
    }
    document.getElementById("message").textContent = error;
    var log = params.get("log");
    document.getElementById("log-line").hidden = !log;
    document.getElementById("log").textContent = log || "";
    var detail = params.get("detail");
    document.getElementById("detail-box").hidden = !detail;
    document.getElementById("detail").textContent = detail || "";
  }
  window.addEventListener("hashchange", render);
  render();
})();
