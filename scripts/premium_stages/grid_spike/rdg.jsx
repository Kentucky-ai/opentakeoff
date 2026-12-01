import React, { useEffect } from "react";
import { DataGrid, renderTextEditor } from "react-data-grid";
import "react-data-grid/lib/styles.css";
import { columns } from "./common.js";
const editable = columns.map(c => ({ ...c, renderEditCell: c.editable ? renderTextEditor : undefined }));
export default function Grid({ rows, setRows }) {
  useEffect(() => { requestAnimationFrame(() => requestAnimationFrame(() => { window.gridReady = performance.now(); })); }, []);
  return <DataGrid aria-label="Synthetic comparison" columns={editable} rows={rows} rowKeyGetter={row => row.id} onRowsChange={setRows} className="viewport rdg-light" rowHeight={32} headerRowHeight={32} />;
}
