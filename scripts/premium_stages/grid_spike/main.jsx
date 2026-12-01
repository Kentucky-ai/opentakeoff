import React, { lazy, Suspense, useEffect, useState } from "react";
import { createRoot } from "react-dom/client";
import { makeRows } from "./common.js";
import "./style.css";
const loaders = { native: () => import("./native.jsx"), rdg: () => import("./rdg.jsx"), tanstack: () => import("./tanstack.jsx"), ag: () => import("./ag.jsx") };
const params = new URLSearchParams(location.search);
const kind = params.get("kind") || "native";
const Grid = lazy(loaders[kind]);
function App() {
  const [rows, setRows] = useState(() => makeRows(Number(params.get("rows") || 200)));
  useEffect(() => {
    window.editCell = (index, key, value) => setRows(previous => previous.map((row, i) => i === index ? { ...row, [key]: value } : row));
    window.valueAt = (index, key) => rows[index][key];
    requestAnimationFrame(() => requestAnimationFrame(() => { window.painted = performance.now(); }));
  }, [rows]);
  return <><h1>{kind} · {rows.length} synthetic rows · 20 columns</h1><Suspense fallback={<p>Loading</p>}><Grid rows={rows} setRows={setRows} /></Suspense></>;
}
createRoot(document.getElementById("root")).render(<App />);
