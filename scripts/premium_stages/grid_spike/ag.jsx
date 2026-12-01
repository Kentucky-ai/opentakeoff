import React, { useEffect, useRef } from "react";
import { createGrid, ModuleRegistry, AllCommunityModule, themeQuartz } from "ag-grid-community";
import { columns } from "./common.js";
ModuleRegistry.registerModules([AllCommunityModule]);
export default function Grid({ rows }) {
  const host = useRef(null), grid = useRef(null);
  useEffect(() => {
    grid.current = createGrid(host.current, { theme: themeQuartz, columnDefs: columns.map(c => ({ field: c.key, headerName: c.name, width: c.width, editable: c.editable, pinned: c.frozen ? "left" : undefined })), rowData: rows, getRowId: params => params.data.id, rowHeight: 32, headerHeight: 32, onFirstDataRendered: () => { requestAnimationFrame(() => requestAnimationFrame(() => { window.gridReady = performance.now(); })); } });
    return () => grid.current.destroy();
  }, []);
  useEffect(() => { grid.current?.setGridOption("rowData", rows); }, [rows]);
  return <div ref={host} className="viewport" />;
}
