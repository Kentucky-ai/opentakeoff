// The shell puts the state in the URL fragment: #starting, #moving, #stopping, #updating, or #error=…&log=…&detail=….
// No IPC: this page cannot call into the shell, it only displays what the fragment says. While a state lasts, a second
// line says how long it has taken and, past the usual time, why (a first start unpacks and checks the bundled runtime).
(function () {
  var STATUS = { starting: "Starting the takeoff engine…", moving: "Moving the workspace…", stopping: "Stopping…", updating: "Installing the update…" };
  // what a longer wait means, by state: [seconds, words] shown once that many seconds have passed
  var LATER = {
    starting: [[6, "Opening your projects"], [15, "First start after an install or update takes a little longer"], [45, "Still starting. Large workspaces take a minute"]],
    moving: [[8, "Copying your projects to the new folder"]],
    updating: [[8, "Replacing the app files"]],
    stopping: [[6, "Saving and closing your projects"]]
  };
  var since = Date.now(), state = null, timer = null;

  function sub() {
    var el = document.getElementById("sub");
    var s = Math.floor((Date.now() - since) / 1000);
    var said = "";
    (LATER[state] || []).forEach(function (p) { if (s >= p[0]) said = p[1]; });
    el.textContent = s >= 3 ? (said ? said + " · " : "") + s + "s" : "";
  }

  function render() {
    var raw = location.hash.replace(/^#/, "");
    var params = new URLSearchParams(raw);
    var error = params.get("error");
    document.getElementById("busy").hidden = !!error;
    document.getElementById("failed").hidden = !error;
    clearInterval(timer);
    if (!error) {
      var next = STATUS[raw] ? raw : "starting";
      if (next !== state) { state = next; since = Date.now(); }
      document.getElementById("status").textContent = STATUS[state];
      sub();
      timer = setInterval(sub, 1000);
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
